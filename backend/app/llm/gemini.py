"""Google Gemini. Check your key and model names with: python -m app.llm.gemini"""

import re
import sys
from typing import Any

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from app.config import get_settings
from app.llm.base import Grounded, LLMError, Prompt, Source, T, Usage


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

    def _call(self, model: str, contents: str, **config) -> tuple[Any, Usage]:
        try:
            response = self.client.models.generate_content(
                model=model, contents=contents, config=types.GenerateContentConfig(**config)
            )
        except errors.APIError as exc:
            raise LLMError(f"Gemini request failed ({exc.code}): {exc.message}") from exc
        meta = response.usage_metadata
        usage = Usage(
            model=model,
            input_tokens=(meta.prompt_token_count or 0) if meta else 0,
            output_tokens=((meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0)) if meta else 0,
        )
        return response, usage

    def generate(self, prompt: Prompt, schema: type[T], fast: bool = False) -> tuple[T, Usage]:
        model = self.settings.gemini_fast_model if fast else self.settings.gemini_model
        total, contents, problem = Usage(), prompt.user, ""
        for _ in range(2):  # the first try, then one repair
            response, usage = self._call(
                model,
                contents,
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

    def research(self, prompt: Prompt) -> tuple[Grounded, Usage]:
        response, usage = self._call(
            self.settings.gemini_model,
            prompt.user,
            system_instruction=prompt.system,
            tools=[types.Tool(google_search=types.GoogleSearch())],
        )
        text = response.text or ""
        if not text:
            raise LLMError("Gemini research returned no text")
        meta = response.candidates[0].grounding_metadata if response.candidates else None
        chunks = (meta.grounding_chunks or []) if meta else []
        # Keep positions aligned with the chunk indices that grounding_supports refers to.
        sources = [
            Source(title=(c.web.title or c.web.domain or "Source"), url=c.web.uri or "")
            if c.web
            else Source("Source", "")
            for c in chunks
        ]
        return Grounded(_with_markers(text, (meta.grounding_supports or []) if meta else []), sources), usage


def _with_markers(text: str, supports: list[Any]) -> str:
    """Insert [n] source markers. Gemini reports positions as UTF-8 byte offsets."""
    raw = text.encode()
    spots = [
        (s.segment.end_index, sorted(set(s.grounding_chunk_indices)))
        for s in supports
        if s.segment and s.segment.end_index and s.grounding_chunk_indices
    ]
    for end, indices in sorted(spots, reverse=True):
        raw = raw[:end] + "".join(f"[{i}]" for i in indices).encode() + raw[end:]
    return raw.decode(errors="ignore")


def check() -> None:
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
    found, _ = llm.research(Prompt("ping", "What is today's top technology story? One sentence."))
    print("Search grounding:", len(found.sources), "sources")


if __name__ == "__main__":
    if not get_settings().gemini_api_key:
        sys.exit("GEMINI_API_KEY is not set. Add it to .env and try again.")
    try:
        check()
    except errors.APIError as exc:
        sys.exit(f"Gemini refused the request ({exc.code}): {exc.message}")
    except LLMError as exc:
        sys.exit(str(exc))
