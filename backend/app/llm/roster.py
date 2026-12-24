"""Which model does which agent's work, and who stands in. Check every one with: python -m app.llm.roster"""

import logging
import sys

from pydantic import BaseModel

from app.config import get_settings
from app.llm.base import Image, LLMError, Prompt, T, Unavailable, Usage
from app.llm.compatible import CompatibleLLM
from app.llm.gemini import GeminiLLM

log = logging.getLogger(__name__)

# The names used in `agent_run`. Everything else is a small job for the supervisor's model.
ROLES = {
    "research": "researcher",
    "search": "researcher",
    "strategy": "strategist",
    "creation": "creator",
    "improve": "creator",
    "optimization": "seo",
    "adaptation": "adapter",
    "quality": "reviewer",
}
ALL_ROLES = ("supervisor", "researcher", "strategist", "creator", "seo", "adapter", "reviewer")


def assigned(role: str) -> tuple[str, str]:
    """The service and the model, from a setting such as groq:openai/gpt-oss-120b."""
    provider, _, model = getattr(get_settings(), f"{role}_model").partition(":")
    return provider, model


def _client(provider: str, model: str, quick: bool):
    settings = get_settings()
    if provider == "gemini":
        return GeminiLLM(quick=quick, model=model)
    key = getattr(settings, f"{provider}_api_key")
    return CompatibleLLM(provider, model, key, quick) if key else None


class TeamLLM:
    """Asks the agent's own model first. If that one cannot answer, Gemini or Groq stands in."""

    def __init__(self, agent: str, quick: bool = False):
        settings = get_settings()
        provider, model = assigned(ROLES.get(agent, "supervisor"))
        first = _client(provider, model, quick)
        if first is None:
            log.info("%s has no key, so Gemini does the work of %s", provider, agent)
        self.gemini = first if isinstance(first, GeminiLLM) else GeminiLLM(quick=quick)
        # Never OpenRouter: its free models may keep what they are sent, so it only gets work it was given.
        groq = None if provider == "groq" else _client("groq", settings.groq_standin_model, quick)
        self.team = [llm for llm in dict.fromkeys([first, self.gemini, groq]) if llm]

    def generate(self, prompt: Prompt, schema: type[T], image: Image | None = None) -> tuple[T, Usage]:
        if image:  # the other models read only text
            return self.gemini.generate(prompt, schema, image)
        problem: Unavailable | None = None
        for llm in self.team:
            try:
                return llm.generate(prompt, schema)
            except Unavailable as exc:
                log.warning("%s could not do %s: %s", llm.model, prompt.task, exc)
                # A busy model may be back in minutes, so that is better news than a daily limit.
                if problem is None or (problem.resets_at and not exc.resets_at):
                    problem = exc
            except LLMError as exc:
                if problem is None:
                    raise
                log.warning("%s could not stand in for %s: %s", llm.model, prompt.task, exc)
        raise problem

    def read_page(self, prompt: Prompt, url: str) -> tuple[str, Usage]:
        return self.gemini.read_page(prompt, url)

    def create_image(self, prompt: Prompt, shape: str) -> tuple[bytes, Usage]:
        return self.gemini.create_image(prompt, shape)


class Ping(BaseModel):
    answer: str


def check() -> bool:
    """Asks each agent's own model one tiny question, without stand-ins."""
    good, results = True, {}
    for role in ALL_ROLES:
        provider, model = assigned(role)
        if (provider, model) not in results:
            llm = _client(provider, model, quick=True)
            if llm is None:
                results[provider, model] = f"no key, so Gemini stands in. Add {provider.upper()}_API_KEY to .env."
            else:
                if isinstance(llm, GeminiLLM):
                    llm.standins = []
                try:
                    _, usage = llm.generate(Prompt("ping", "Answer with the word ok."), Ping)
                    results[provider, model] = "ok" if usage.model == model else f"ok, answered by {usage.model}"
                except LLMError as exc:
                    results[provider, model] = f"FAILED. {exc}"
        result = results[provider, model]
        good = good and result.startswith("ok")
        print(f"{role:<11} {provider:<11} {model:<24} {result}")
    return good


if __name__ == "__main__":
    if not get_settings().gemini_api_key:
        sys.exit("GEMINI_API_KEY is not set. Add it to .env and try again.")
    sys.exit(0 if check() else 1)
