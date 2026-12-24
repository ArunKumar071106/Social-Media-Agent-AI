"""Records every agent run, and gives agents a model client that counts tokens and keeps finished answers."""

import hashlib
import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import select, update

from app.db import transaction
from app.llm.base import Image, Prompt, RequestFailed, T, Usage, get_llm
from app.models import AgentRun, now


class MeteredLLM:
    def __init__(
        self, agent: str, quick: bool = False, run_id: uuid.UUID | None = None, answers: dict | None = None
    ) -> None:
        self.llm = get_llm(agent, quick)
        self.usage = Usage()
        self.run_id = run_id  # where to keep answers, if they are kept
        self.answers = answers or {}

    def generate(self, prompt: Prompt, schema: type[T], image: Image | None = None) -> T:
        key = self._key(prompt, schema.__name__)
        if not image and key in self.answers:
            return schema.model_validate(self.answers[key])
        value, usage = self.llm.generate(prompt, schema, image)
        self.usage.add(usage)
        if not image:
            self._keep(key, value.model_dump(mode="json"))
        return value

    def read_page(self, prompt: Prompt, url: str) -> str:
        key = self._key(prompt, "page", url)
        if key in self.answers:
            return self.answers[key]
        value, usage = self.llm.read_page(prompt, url)
        self.usage.add(usage)
        if value:  # a page that could not be read is worth another try
            self._keep(key, value)
        return value

    def create_image(self, prompt: Prompt, shape: str) -> bytes:
        value, usage = self.llm.create_image(prompt, shape)
        self.usage.add(usage)
        return value

    def _key(self, prompt: Prompt, *more) -> str:
        """The exact question. Demo answers never count as real ones."""
        question = [type(self.llm).__name__, prompt.task, prompt.system, prompt.user, *more]
        return hashlib.sha256(json.dumps(question).encode()).hexdigest()

    def _keep(self, key: str, value) -> None:
        # PostgreSQL cannot store the NUL character. Such an answer is simply not kept.
        if self.run_id is None or "\\u0000" in json.dumps(value):
            return
        self.answers[key] = value
        with transaction() as db:
            db.execute(
                update(AgentRun)
                .where(AgentRun.id == self.run_id)
                .values(answers=AgentRun.answers.concat({key: value}))
            )


@contextmanager
def agent_run(
    agent: str,
    brand_id: uuid.UUID,
    campaign_id: uuid.UUID | None = None,
    item_id: uuid.UUID | None = None,
    quick: bool = False,
) -> Iterator[MeteredLLM]:
    """`quick` is for buttons. Other runs are steps: if the AI service fails halfway, the next run of the same step
    continues with the answers this one already has."""
    same_step = (
        AgentRun.agent == agent,
        AgentRun.brand_id == brand_id,
        AgentRun.campaign_id.is_not_distinct_from(campaign_id),
        AgentRun.item_id.is_not_distinct_from(item_id),
        AgentRun.answers != {},
    )
    answers: dict = {}
    with transaction() as db:
        if not quick:
            for earlier in db.scalars(select(AgentRun.answers).where(*same_step)):
                answers |= earlier
        run = AgentRun(agent=agent, brand_id=brand_id, campaign_id=campaign_id, item_id=item_id)
        db.add(run)
        db.flush()
        run_id = run.id
    llm = MeteredLLM(agent, quick, None if quick else run_id, answers)
    error, unfinished = "", False
    try:
        yield llm
    except Exception as exc:
        error = str(exc)[:2000] or type(exc).__name__
        # Only if the AI service failed. If an answer caused the problem, keeping it would break every new try too.
        unfinished = isinstance(exc, RequestFailed)
        raise
    finally:
        with transaction() as db:
            if run := db.get(AgentRun, run_id):
                run.status = "failed" if error else "done"
                run.error = error
                run.model = llm.usage.model
                run.input_tokens = llm.usage.input_tokens
                run.output_tokens = llm.usage.output_tokens
                run.finished_at = now()
            if not quick and not unfinished:
                db.flush()
                db.execute(update(AgentRun).where(*same_step).values(answers={}))
