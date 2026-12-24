"""Google Gemini. Check your key, models and a link with: python -m app.llm.gemini [link] [--image]"""

import logging
import random
import re
import sys
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
import httpx2
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from app.config import get_settings
from app.llm.base import Image, LLMError, Prompt, RequestFailed, T, Usage

log = logging.getLogger(__name__)

# Used by the check when no link is given. A real article, because the model may answer about a tiny page from memory.
TEST_PAGE = "https://docs.python.org/3/tutorial/appetite.html"
OPEN_PAGE = (
    "Open this page with the URL context tool, then answer only from what it says. Do not answer from memory: {url}",
    "Your last answer could not be used. You must call the URL context tool to open this page before you write "
    "anything, and then write an answer based on it: {url}",
)


ANSWER_TIME = 300  # seconds for one request
QUICK_TIME = 120  # seconds for everything a button does. The web server waits 200, see frontend/next.config.ts
MIN_TIME = 10  # Google refuses shorter limits
LONGEST_WAIT = 60  # a longer wait is not worth holding a worker for


class _Unavailable(RequestFailed):
    """This model cannot answer now, but another one might."""


def _quota(exc: errors.APIError) -> tuple[bool, bool, bool, float | None]:
    """What a 429 is about: a daily limit, the free plan, a model without any quota, and the wait Google asks for."""
    body = exc.details if isinstance(exc.details, dict) else {}
    body = body.get("error", body)
    details = [d for d in body.get("details") or [] if isinstance(d, dict)] if isinstance(body, dict) else []
    broken = [v for d in details for v in d.get("violations") or []]
    names = " ".join(str(v.get("quotaId", "")) for v in broken)
    wait = next((m for d in details if (m := re.fullmatch(r"([\d.]+)s", str(d.get("retryDelay", ""))))), None)
    return (
        "PerDay" in names,
        "FreeTier" in names,
        any(str(v.get("quotaValue")) == "0" for v in broken),
        float(wait[1]) if wait else None,
    )


def _next_reset() -> datetime:
    """Google resets daily limits at midnight Pacific time."""
    pacific = datetime.now(ZoneInfo("America/Los_Angeles"))
    return (pacific + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


class GeminiLLM:
    def __init__(self, client: Any = None, quick: bool = False):
        self.settings = get_settings()
        # No retries in the client: it would repeat requests that cannot work. See _ask.
        self.client = client or genai.Client(api_key=self.settings.gemini_api_key)
        self.deadline = time.monotonic() + QUICK_TIME if quick else None
        self.used_up: dict[str, _Unavailable] = {}  # models whose daily limit is reached

    def _call(self, model: str, contents: Any, **config) -> tuple[Any, Usage]:
        """Asks the model and, if it is not available, the other text model once."""
        text_models = (self.settings.gemini_model, self.settings.gemini_fast_model)
        try:
            return self._ask(model, contents, config)
        except _Unavailable as exc:
            problem = exc
        # Never for images, because each one costs money.
        other = next((m for m in text_models if m != model), None) if model in text_models else None
        if other and (self.deadline is None or self._time_left() > MIN_TIME):
            log.warning("%s is not available, trying %s", model, other)
            try:
                return self._ask(other, contents, config, repeat=False)
            except RequestFailed as exc:
                # A busy model may be back in minutes, so that is the better news than a daily limit.
                if problem.resets_at and isinstance(exc, _Unavailable):
                    problem = exc
        raise problem

    def _time_left(self) -> float:
        return ANSWER_TIME if self.deadline is None else self.deadline - time.monotonic()

    def _ask(self, model: str, contents: Any, config: dict, repeat: bool = True) -> tuple[Any, Usage]:
        if model in self.used_up:
            raise self.used_up[model]
        tries = 0
        while True:
            tries += 1
            try:
                return self._send(model, contents, config)
            except errors.APIError as exc:
                log.warning("Gemini request to %s failed (%s): %s", model, exc.code, exc.message)
                problem, wait = self._judge(model, exc, tries)
            except (httpx.TransportError, httpx2.TransportError) as exc:  # the SDK uses either
                log.warning("Gemini request to %s failed: %s", model, type(exc).__name__)
                problem = _Unavailable("Gemini did not answer in time. Wait a few minutes, then try again.")
                wait = 1 if tries < 2 else None
            if not repeat or wait is None or self._time_left() - wait < MIN_TIME:
                raise problem
            time.sleep(wait)

    def _judge(self, model: str, exc: errors.APIError, tries: int) -> tuple[RequestFailed, float | None]:
        """What to tell people, and how long to wait before asking again. None means do not."""
        if exc.code == 429:
            daily, free, never, wait = _quota(exc)
            if never:
                return _Unavailable(f"Your Gemini plan does not include {model}. Turn on billing to use it."), None
            if daily:
                used = "Today's free Gemini requests are used up." if free else "Today's Gemini limit is reached."
                self.used_up[model] = _Unavailable(used, _next_reset())
                return self.used_up[model], None
            busy = _Unavailable(
                "Gemini is getting too many requests from this key. Wait a few minutes, then try again."
            )
            wait = 10 if wait is None else wait + 1
            return busy, wait if tries < 3 and wait <= LONGEST_WAIT + 1 else None
        if exc.code in (500, 502, 503):
            wait = (3 if self.deadline else 10) * tries + random.random()
            return _Unavailable("Gemini is busy. Wait a few minutes, then try again."), wait if tries < 3 else None
        if exc.code in (408, 504):
            late = _Unavailable("Gemini did not answer in time. Wait a few minutes, then try again.")
            return late, 1 if tries < 2 else None
        return RequestFailed(f"Gemini refused the request ({exc.code}): {exc.message}"), None

    def _send(self, model: str, contents: Any, config: dict) -> tuple[Any, Usage]:
        limit = types.HttpOptions(timeout=int(max(self._time_left(), MIN_TIME) * 1000))
        response = self.client.models.generate_content(
            model=model, contents=contents, config=types.GenerateContentConfig(http_options=limit, **config)
        )
        meta = response.usage_metadata
        usage = Usage(
            model=model,
            input_tokens=(meta.prompt_token_count or 0) if meta else 0,
            output_tokens=((meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0)) if meta else 0,
        )
        return response, usage

    def generate(
        self, prompt: Prompt, schema: type[T], fast: bool = False, image: Image | None = None
    ) -> tuple[T, Usage]:
        model = self.settings.gemini_fast_model if fast else self.settings.gemini_model
        total, contents, problem = Usage(), prompt.user, ""
        picture = [types.Part.from_bytes(data=image[0], mime_type=image[1])] if image else []
        for _ in range(2):  # the first try, then one repair
            response, usage = self._call(
                model,
                [*picture, contents] if picture else contents,
                system_instruction=prompt.system,
                response_mime_type="application/json",
                response_json_schema=schema.model_json_schema(),
            )
            total.add(usage)
            try:
                return schema.model_validate_json(response.text or ""), total
            except ValidationError as exc:
                problem = "; ".join(f"{e['loc']}: {e['msg']}" for e in exc.errors()[:8])
                contents = (
                    f"{prompt.user}\n\nYour previous answer did not match the schema ({problem}). "
                    "Answer again with valid JSON only."
                )
        log.warning("Unusable output for %s: %s", prompt.task, problem)
        raise RequestFailed("Gemini gave an answer the app could not use. Try again.")

    def create_image(self, prompt: Prompt, shape: str) -> tuple[bytes, Usage]:
        response, usage = self._call(
            self.settings.gemini_image_model,
            f"{prompt.instructions.strip()}\n\n{prompt.user}",
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio=shape),
        )
        content = response.candidates[0].content if response.candidates else None
        # Thinking models can send drafts first. They are marked, and the final picture is not.
        pictures = (
            [p.inline_data.data for p in (content.parts or []) if p.inline_data and not p.thought] if content else []
        )
        if not pictures:
            raise LLMError(
                "Gemini did not create an image. It may have refused the visual brief. Change it and try again."
            )
        return pictures[-1], usage

    def read_page(self, prompt: Prompt, url: str) -> tuple[str, Usage]:
        """Opens only the given page. Do not add the Google Search tool here, see app/agents/research.py."""
        text, problem, usage = self._read(prompt, url)
        if problem:
            # Only the site name, because the rest of a link can hold private tokens.
            log.warning("Could not read a page on %s: %s", urlsplit(url).hostname, problem)
        return text, usage

    def _read(self, prompt: Prompt, url: str) -> tuple[str, str, Usage]:
        """The text, or an empty text and the reason. The text counts only if Google confirms the page was read."""
        total, problem = Usage(), ""
        for ask in OPEN_PAGE:
            response, usage = self._call(
                self.settings.gemini_model,
                f"{prompt.user}\n\n{ask.format(url=url)}",
                system_instruction=prompt.system,
                tools=[types.Tool(url_context=types.UrlContext())],
            )
            total.add(usage)
            meta = response.candidates[0].url_context_metadata if response.candidates else None
            statuses = [m.url_retrieval_status for m in (meta.url_metadata or [])] if meta else []
            if not statuses:
                problem = "Gemini answered without opening the page"
            elif types.UrlRetrievalStatus.URL_RETRIEVAL_STATUS_SUCCESS not in statuses:
                names = sorted({getattr(st, "value", None) or "no status" for st in statuses})
                return "", f"Google could not open the page ({', '.join(names)})", total
            elif text := (response.text or "").strip():
                return text, "", total
            else:
                problem = "Gemini opened the page but wrote nothing about it"
        return "", problem, total


def check(url: str = TEST_PAGE, image: bool = False) -> None:
    from app.search import _tavily

    llm = GeminiLLM()
    names = sorted(
        re.sub("^models/", "", m.name)
        for m in llm.client.models.list()
        if "generateContent" in (m.supported_actions or [])
    )
    print("Models your key can use:\n  " + "\n  ".join(names))
    for name in {llm.settings.gemini_model, llm.settings.gemini_fast_model}:
        print(f"{name}: {'available' if name in names else 'NOT AVAILABLE, change it in .env'}")

    class Ping(BaseModel):
        answer: str

    print("Structured output:", llm.generate(Prompt("ping", "Answer with the word ok."), Ping)[0].answer)
    text, problem, _ = llm._read(Prompt("ping", "Say in one sentence what the page is about."), url)
    if text:
        print(f"Reading a link: ok\n  {url}\n  {text}")
    else:
        print(f"Reading a link: FAILED. {problem}.\n  {url}\n  Try the check again with a link of your own.")

    if llm.settings.tavily_api_key:
        with httpx.Client(timeout=20) as http:
            print(f"Finding links: ok, {len(_tavily(http, 'how to write alt text'))} results")
    else:
        print("Finding links: off. Add TAVILY_API_KEY to .env to turn it on.")
    if not llm.settings.gemini_image_model:
        print("Creating images: off. Set GEMINI_IMAGE_MODEL in .env to turn it on. Google charges for each image.")
    elif image:
        data, _ = llm.create_image(Prompt("ping", "Create a simple picture of a green leaf."), "1:1")
        print(f"Creating images: ok, {len(data) // 1024} KB")
    else:
        print("Creating images: on, not tested. Add --image to test it. Google charges for one image.")


if __name__ == "__main__":
    from app.search import SearchFailed

    if not get_settings().gemini_api_key:
        sys.exit("GEMINI_API_KEY is not set. Add it to .env and try again.")
    try:
        links = [a for a in sys.argv[1:] if not a.startswith("--")]
        check(*links[:1], image="--image" in sys.argv)
    except errors.APIError as exc:
        sys.exit(f"Gemini refused the request ({exc.code}): {exc.message}")
    except (LLMError, SearchFailed) as exc:
        sys.exit(str(exc))
