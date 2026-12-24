"""Which model each agent uses, what is sent to Groq and OpenRouter, and who stands in."""

import json
import time
from types import SimpleNamespace as NS

import httpx
import pytest
from pydantic import ValidationError

from app.agents.outputs import MasterContent, SkillReview, StrategyProposal, variant_schema
from app.config import Settings, get_settings
from app.llm import compatible, roster
from app.llm.base import LLMError, Prompt, RequestFailed, Unavailable, Usage
from app.llm.compatible import CompatibleLLM, strict_schema

P = Prompt("t", "Do it.", {"a": 1})
GOOD = '{"answer": "ok"}'


def reply(content=GOOD, **more):
    usage = {"prompt_tokens": 7, "completion_tokens": 3}
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": usage} | more)


def fail(status, message="no", headers=None, **error):
    return httpx.Response(status, headers=headers, json={"error": {"message": message, "code": status} | error})


@pytest.fixture
def ask(monkeypatch):
    """Runs one request against scripted answers. Returns the outcome, the requests and the waits."""

    def run(*script, provider="groq", model="m", quick=False):
        clock, sent, waits, answers = [1000.0], [], [], iter(script)

        def sleep(seconds):
            waits.append(round(seconds))
            clock[0] += seconds

        monkeypatch.setattr(compatible, "time", NS(monotonic=lambda: clock[0], sleep=sleep, time=time.time))
        monkeypatch.setattr(compatible, "random", NS(random=lambda: 0))

        def answer(request):
            sent.append(request)
            found = next(answers)
            if isinstance(found, Exception):
                raise found
            return found

        llm = CompatibleLLM(provider, model, "secret-key", quick, httpx.MockTransport(answer))
        try:
            outcome = llm.generate(P, roster.Ping)
        except LLMError as exc:
            outcome = exc
        return outcome, sent, waits

    return run


def test_the_request(ask):
    (value, usage), [sent], _ = ask(reply())
    assert value.answer == "ok" and usage == Usage("m", 7, 3)
    assert str(sent.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert sent.headers["authorization"] == "Bearer secret-key"
    body = json.loads(sent.content)
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["messages"][0]["content"] == P.system and body["messages"][1]["content"] == P.user
    # Free models differ, so they are also told the schema, and the answer says which one it was.
    (value, usage), [sent], _ = ask(reply(f"Sure:\n```json\n{GOOD}\n```", model="some/model"), provider="openrouter")
    assert value.answer == "ok" and usage.model == "some/model"
    assert (
        sent.url.host == "openrouter.ai"
        and "matches this schema" in json.loads(sent.content)["messages"][0]["content"]
    )


@pytest.mark.parametrize("schema", [MasterContent, SkillReview, StrategyProposal, variant_schema("youtube")])
def test_schemas_fit_strict_mode(schema):
    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False and node["required"] == list(node["properties"])
            assert not {"minimum", "maximum"} & set(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    result = strict_schema(schema.model_json_schema())
    walk(result)
    assert set(result["properties"]) == set(schema.model_fields)  # a field called "title" stays


def test_limits_move_to_the_description():
    impact = strict_schema(SkillReview.model_json_schema())["$defs"]["Suggestion"]["properties"]["impact"]
    assert impact == {"type": "integer", "description": "at least 1, at most 5"}


def test_problems(ask):
    assert ask(fail(429, headers={"retry-after": "7"}), reply())[2] == [8]
    exc, sent, waits = ask(fail(429, "Limit reached on tokens per day (TPD)", {"retry-after": "20"}))
    assert isinstance(exc, Unavailable) and exc.resets_at and len(sent) == 1 and waits == []
    exc, sent, _ = ask(fail(429, headers={"retry-after": "900"}))
    assert len(sent) == 1 and "limit for m is reached" in str(exc)
    reset = {"X-RateLimit-Reset": str(int((time.time() + 7200) * 1000))}
    exc, sent, _ = ask(fail(429, "free-models-per-day", metadata={"headers": reset}), provider="openrouter")
    assert len(sent) == 1 and exc.resets_at
    for code in (400, 402, 404, 413):
        exc, sent, _ = ask(fail(code))
        assert isinstance(exc, Unavailable) and len(sent) == 1
    exc, sent, _ = ask(fail(401))
    assert not isinstance(exc, Unavailable) and "GROQ_API_KEY" in str(exc) and "secret-key" not in str(exc)
    assert ask(fail(400, "Failed to validate JSON", code="json_validate_failed"), reply())[0][0].answer == "ok"
    hidden = httpx.Response(200, json={"error": {"code": 502, "message": "down"}})
    assert ask(hidden, reply(), provider="openrouter")[0][0].answer == "ok"
    odd = [httpx.Response(200, text=t) for t in ("[]", "", '{"choices": []}')]
    assert isinstance(ask(*odd)[0], Unavailable)
    exc, sent, _ = ask(reply("nonsense"), reply(None))
    assert isinstance(exc, Unavailable) and "did not match" in json.loads(sent[1].content)["messages"][1]["content"]
    assert ask(fail(503), fail(503), fail(503), quick=True)[2] == [2, 4]


# Who does what


class Stub:
    asked: list = []

    def __init__(self, name, outcomes):
        self.model, self.outcomes = name, outcomes

    def generate(self, prompt, schema, image=None):
        Stub.asked.append(self.model)
        outcome = self.outcomes.get(self.model, "ok")
        if isinstance(outcome, Exception):
            raise outcome
        return outcome, Usage(self.model)


@pytest.fixture
def team(monkeypatch):
    def run(agent, outcomes=None, keys=("groq", "openrouter"), image=None):
        Stub.asked = []
        monkeypatch.setattr(
            roster,
            "GeminiLLM",
            type(
                "G",
                (Stub,),
                {
                    "__init__": lambda self, quick=False, model="": Stub.__init__(
                        self, model or "gemini-standin", outcomes or {}
                    )
                },
            ),
        )
        monkeypatch.setattr(roster, "CompatibleLLM", lambda provider, model, key, quick: Stub(model, outcomes or {}))
        for name in ("groq", "openrouter"):
            monkeypatch.setattr(get_settings(), f"{name}_api_key", "k" if name in keys else "")
        try:
            roster.TeamLLM(agent).generate(P, roster.Ping, image)
        except LLMError as exc:
            return exc
        return Stub.asked

    return run


def test_every_agent_has_its_model(team):
    flash, big = "gemini-3.8-flash", "openai/gpt-oss-120b"
    expected = {
        "research": flash,
        "search": flash,
        "strategy": flash,
        "style": flash,
        "alt_text": flash,
        "creation": big,
        "improve": big,
        "optimization": "gemini-3.5-flash-lite",
        "adaptation": "openai/gpt-oss-20b",
        "quality": flash,
    }
    assert {agent: team(agent)[0] for agent in expected} == expected


def test_stand_ins(team, monkeypatch):
    monkeypatch.setattr(get_settings(), "reviewer_model", "openrouter:openrouter/free")
    down, free, big = Unavailable("Busy."), "openrouter/free", "openai/gpt-oss-120b"
    assert team("quality", {free: down}) == [free, "gemini-standin"]
    assert team("quality", {free: down, "gemini-standin": down}) == [free, "gemini-standin", big]
    assert team("strategy", {"gemini-3.8-flash": down}) == ["gemini-3.8-flash", big]
    assert team("creation", {big: down, "gemini-standin": down}) is down  # never OpenRouter
    assert team("quality", keys=()) == ["gemini-standin"]
    assert team("creation", {big: RequestFailed("Wrong key.")}).args == ("Wrong key.",)  # say so, do not hide it
    assert team("quality", {free: down, "gemini-standin": RequestFailed("Wrong key.")}) == [
        free,
        "gemini-standin",
        big,
    ]
    assert team("creation", image=(b"", "image/png")) == ["gemini-standin"]


def test_settings_must_name_a_service():
    assert Settings(reviewer_model="openrouter:a/b:free").reviewer_model == "openrouter:a/b:free"
    for bad in ("gpt", "openai:gpt", "groq:"):
        with pytest.raises(ValidationError, match="service:model"):
            Settings(creator_model=bad)


def test_the_check_shows_each_agent(team, capsys, monkeypatch):
    monkeypatch.setattr(get_settings(), "reviewer_model", "openrouter:openrouter/free")
    team("quality", {"openai/gpt-oss-20b": Unavailable("Down.")}, keys=("groq",))
    assert roster.check() is False
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 7
    assert "FAILED. Down." in out[5] and "Add OPENROUTER_API_KEY" in out[6] and out[0].endswith("ok")
