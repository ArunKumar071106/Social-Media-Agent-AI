"""Groq and OpenRouter. Both use the request format that OpenAI introduced."""

import copy
import json
import logging
import random
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from pydantic import ValidationError

from app.llm.base import LLMError, Prompt, RequestFailed, T, Unavailable, Usage

log = logging.getLogger(__name__)

ADDRESSES = {"groq": "https://api.groq.com/openai/v1", "openrouter": "https://openrouter.ai/api/v1"}
NAMES = {"groq": "Groq", "openrouter": "OpenRouter"}
ANSWER_TIME = 120  # seconds for one request
QUICK_TIME = 45  # leaves time for a stand-in, see QUICK_TIME in gemini.py
MIN_TIME = 5
LONGEST_WAIT = 60
# Strict mode does not accept these, so they move to the description. Pydantic still checks them.
LIMITS = {"minimum": "at least", "maximum": "at most", "maxLength": "at most this many characters:"}


def strict_schema(schema: dict) -> dict:
    """Every object lists all its fields and allows no others, as strict mode asks."""

    def fix(node: Any) -> Any:
        if isinstance(node, list):
            return [fix(n) for n in node]
        if not isinstance(node, dict):
            return node
        notes = [f"{words} {node[k]}" for k, words in LIMITS.items() if isinstance(node.get(k), int)]
        node = {k: fix(v) for k, v in node.items() if k not in LIMITS and not (k == "title" and isinstance(v, str))}
        if notes:
            node["description"] = ". ".join([*filter(None, [node.get("description")]), ", ".join(notes)])
        if node.get("type") == "object":
            node |= {"additionalProperties": False, "required": list(node.get("properties", {}))}
        return node

    return fix(copy.deepcopy(schema))


def _json_part(text: str) -> str:
    """Some free models wrap the JSON in a code block or a sentence."""
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if 0 <= start < end else text


class _Problem(Exception):
    def __init__(self, code: int, message: str, wait: float | None = None):
        super().__init__(message)
        self.code, self.wait = code, wait


def _wait(headers: Any) -> float | None:
    """Seconds until the service accepts requests again, if it says so."""
    named = {str(k).lower(): str(v) for k, v in dict(headers or {}).items()}
    try:
        if "retry-after" in named:
            return max(float(named["retry-after"]), 0)
        if "x-ratelimit-reset" in named:  # OpenRouter: the moment, in milliseconds
            return max(float(named["x-ratelimit-reset"]) / 1000 - time.time(), 0)
    except ValueError:
        pass
    return None


class CompatibleLLM:
    def __init__(
        self,
        provider: str,
        model: str,
        key: str,
        quick: bool = False,
        transport: httpx.BaseTransport | None = None,
    ):
        self.provider, self.model, self.name = provider, model, NAMES[provider]
        self.http = httpx.Client(
            base_url=ADDRESSES[provider], headers={"authorization": f"Bearer {key}"}, transport=transport
        )
        self.deadline = time.monotonic() + QUICK_TIME if quick else None
        self.used_up: Unavailable | None = None

    def _time_left(self) -> float:
        return ANSWER_TIME if self.deadline is None else self.deadline - time.monotonic()

    def generate(self, prompt: Prompt, schema: type[T]) -> tuple[T, Usage]:
        shape = strict_schema(schema.model_json_schema())
        system = prompt.system
        if self.provider == "openrouter":  # not every free model follows response_format
            system += f"\n\nAnswer only with JSON that matches this schema:\n{json.dumps(shape)}"
        total, question = Usage(), prompt.user
        for _ in range(2):  # the first try, then one repair
            text, usage = self._ask(system, question, schema.__name__, shape)
            total.add(usage)
            try:
                return schema.model_validate_json(_json_part(text)), total
            except ValidationError as exc:
                problem = "; ".join(f"{e['loc']}: {e['msg']}" for e in exc.errors()[:8])
                question = (
                    f"{prompt.user}\n\nYour previous answer did not match the schema ({problem}). "
                    "Answer again with valid JSON only."
                )
        log.warning("Unusable output for %s from %s: %s", prompt.task, usage.model, problem)
        raise Unavailable(f"{self.name} gave an answer the app could not use. Try again.")

    def _ask(self, system: str, question: str, name: str, shape: dict) -> tuple[str, Usage]:
        if self.used_up:
            raise self.used_up
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": question}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": shape},
            },
        }
        tries = 0
        while True:
            tries += 1
            if self._time_left() < MIN_TIME:
                raise Unavailable(f"{self.name} did not answer in time. Wait a few minutes, then try again.")
            try:
                return self._send(body)
            except _Problem as exc:
                log.warning("%s request to %s failed (%s): %s", self.name, self.model, exc.code, exc)
                problem, wait = self._judge(exc, tries)
            except httpx.HTTPError as exc:
                log.warning("%s request to %s failed: %s", self.name, self.model, type(exc).__name__)
                problem = Unavailable(f"{self.name} did not answer in time. Wait a few minutes, then try again.")
                wait = 1 if tries < 2 else None
            if wait is None or self._time_left() - wait < MIN_TIME:
                raise problem
            time.sleep(wait)

    def _send(self, body: dict) -> tuple[str, Usage]:
        started, limit = time.monotonic(), self._time_left()
        # Read as it arrives: OpenRouter sends blank lines while it waits, which would defeat a simple time limit.
        with self.http.stream("POST", "/chat/completions", json=body, timeout=limit) as response:
            raw = bytearray()
            for chunk in response.iter_bytes():
                raw += chunk
                if time.monotonic() - started > limit:
                    raise httpx.ReadTimeout("too slow")
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        data = data if isinstance(data, dict) else {}
        choice = next(iter(data.get("choices") or []), None) or {}
        error = data.get("error") or choice.get("error")  # OpenRouter can send errors with status 200
        if response.status_code >= 400 or error or not choice:
            error = error if isinstance(error, dict) else {"message": str(error or "no answer")}
            code = response.status_code if response.status_code >= 400 else error.get("code")
            meta = error.get("metadata")
            wait = _wait(response.headers)
            if wait is None and isinstance(meta, dict):
                wait = _wait(meta.get("headers"))
            raise _Problem(code if isinstance(code, int) else 502, str(error.get("message"))[:500], wait)
        used = data.get("usage") or {}
        # OpenRouter's free router says here which model it picked.
        return (choice.get("message") or {}).get("content") or "", Usage(
            model=str(data.get("model") or self.model)[:100],
            input_tokens=used.get("prompt_tokens") or 0,
            output_tokens=used.get("completion_tokens") or 0,
        )

    def _judge(self, exc: _Problem, tries: int) -> tuple[LLMError, float | None]:
        """What to tell people, and how long to wait before asking again. None means do not."""
        if exc.code == 401:
            setting = f"{self.provider.upper()}_API_KEY"
            return RequestFailed(f"{self.name} did not accept the key. Check {setting} in .env."), None
        if exc.code == 429:
            wait = 10 * tries if exc.wait is None else exc.wait + 1
            daily = re.search(r"per[ -]day|\b[RT]PD\b", str(exc), re.I)
            if wait <= LONGEST_WAIT and not daily:
                busy = f"{self.name} is getting too many requests from this key. Wait a few minutes, then try again."
                return Unavailable(busy), wait if tries < 3 else None
            back = datetime.now(UTC) + timedelta(seconds=exc.wait) if exc.wait else None
            self.used_up = Unavailable(f"The {self.name} limit for {self.model} is reached.", back)
            return self.used_up, None
        if exc.code == 408 or exc.code >= 500:
            wait = (2 if self.deadline else 5) * tries + random.random()
            busy = Unavailable(f"{self.name} is busy. Wait a few minutes, then try again.")
            return busy, wait if tries < 3 else None
        if exc.code == 400 and "json" in str(exc).lower():  # it could not make its own answer fit the schema
            failed = Unavailable(f"{self.name} gave an answer the app could not use. Try again.")
            return failed, 0 if tries < 2 else None
        # Too long for the plan, no credit, no such model, or no free model allowed by the account's settings.
        return Unavailable(f"{self.name} refused the request ({exc.code}): {exc}"), None
