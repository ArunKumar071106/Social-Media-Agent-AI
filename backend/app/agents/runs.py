"""Records every agent run, and gives agents a model client that counts tokens."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from app.db import transaction
from app.llm.base import Image, Prompt, T, Usage, get_llm
from app.models import AgentRun, now


class MeteredLLM:
    def __init__(self) -> None:
        self.llm = get_llm()
        self.usage = Usage()

    def generate(self, prompt: Prompt, schema: type[T], fast: bool = False, image: Image | None = None) -> T:
        value, usage = self.llm.generate(prompt, schema, fast, image)
        self.usage.add(usage)
        return value

    def read_page(self, prompt: Prompt, url: str) -> str:
        value, usage = self.llm.read_page(prompt, url)
        self.usage.add(usage)
        return value

    def create_image(self, prompt: Prompt, shape: str) -> bytes:
        value, usage = self.llm.create_image(prompt, shape)
        self.usage.add(usage)
        return value


@contextmanager
def agent_run(
    agent: str, brand_id: uuid.UUID, campaign_id: uuid.UUID | None = None, item_id: uuid.UUID | None = None
) -> Iterator[MeteredLLM]:
    with transaction() as db:
        run = AgentRun(agent=agent, brand_id=brand_id, campaign_id=campaign_id, item_id=item_id)
        db.add(run)
        db.flush()
        run_id = run.id
    llm = MeteredLLM()
    error = ""
    try:
        yield llm
    except Exception as exc:
        error = str(exc)[:2000] or type(exc).__name__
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
