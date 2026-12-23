"""Google Gemini. Check your key, models and a link with: python -m app.llm.gemini [link] [--image]"""

import logging
import re
import sys
from typing import Any
from urllib.parse import urlsplit

import httpx
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from app.config import get_settings
from app.llm.base import Image, LLMError, Prompt, T, Usage

log = logging.getLogger(__name__)

# Used by the check when no link is given. A real article, because the model may answer about a tiny page from memory.
TEST_PAGE = "https://docs.python.org/3/tutorial/appetite.html"
OPEN_PAGE = (
    "Open this page with the URL context tool, then answer only from what it says. Do not answer from memory: {url}",
    "Your last answer could not be used. You must call the URL context tool to open this page before you write "
    "anything, and then write an answer based on it: {url}",
)


class GeminiLLM:
    def __init__(self, client: Any = None):
        self.settings = get_settings()
        self.client = client or genai.Client(
            api_key=self.settings.gemini_api_key,
            http_options=types.HttpOptions(
                timeout=180_000,
                retry_options=types.HttpRetryOptions(
                    attempts=4,
                    initial_delay=2,
                    max_delay=30,
                    http_status_codes=[408, 429, 500, 502, 503, 504],
                ),
            ),
        )

    def _call(self, model: str, contents: Any, **config) -> tuple[Any, Usage]:
        try:
            response = self.client.models.generate_content(
                model=model, contents=contents, config=types.GenerateContentConfig(**config)
            )
        except errors.APIError as exc:
            raise LLMError(f"Gemini request failed ({exc.code}): {exc.message}") from exc
        except httpx.HTTPError as exc:
            raise LLMError("Gemini did not answer in time. Try again.") from exc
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
        raise LLMError(f"Gemini returned unusable output for {prompt.task}: {problem}")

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
