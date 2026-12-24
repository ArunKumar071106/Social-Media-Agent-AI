import json

import httpx
import pytest

from app import search
from app.config import get_settings
from app.llm.fake import FakeLLM

GOAL = "Show Acme Corp clients of CodeDock what RAG is"


def result(url, title="T"):
    return {"url": url, "title": title, "content": "Some  text"}


@pytest.fixture
def tavily(monkeypatch):
    """The real code path, with a stand-in for Tavily's server."""
    sent, answers = [], []

    def handle(request):
        sent.append(request)
        return answers.pop(0) if len(answers) > 1 else answers[0]

    client = httpx.Client
    monkeypatch.setattr(search.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handle), **kw))
    monkeypatch.setattr(get_settings(), "tavily_api_key", "tv-secret")
    monkeypatch.setattr(type(get_settings()), "use_gemini", property(lambda s: True))
    # The model stays the demo one: only the search itself takes the real path.
    monkeypatch.setattr("app.agents.runs.get_llm", lambda agent, quick: FakeLLM())
    return sent, answers


def find(world, person=None, brand=None):
    return (person or world.owner).post(f"/api/brands/{brand or world.brand_id}/find-links", json={"goal": GOAL})


def test_only_short_search_words_leave_the_app(world, tavily):
    sent, answers = tavily
    words = ["what is RAG", "CodeDock RAG guide", "code dock services", "what is RAG", "RAG use cases"]
    FakeLLM.overrides["search_words"] = lambda p: {"searches": words}
    answers.append(httpx.Response(200, json={"results": [result("https://a.com/1")]}))
    r = find(world)
    assert r.status_code == 200 and r.json()["searches"] == ["what is RAG", "RAG use cases"]
    bodies = [json.loads(s.content) for s in sent]
    assert [b["query"] for b in bodies] == ["what is RAG", "RAG use cases"]
    assert all(s.headers["authorization"] == "Bearer tv-secret" for s in sent)
    everything = b"".join(s.content for s in sent).lower()
    assert b"codedock" not in everything and b"acme" not in everything
    assert "tv-secret" not in r.text


def test_a_search_that_only_names_the_brand_is_not_sent(world, tavily):
    sent, _ = tavily
    FakeLLM.overrides["search_words"] = lambda p: {"searches": ["codedock reviews", " "]}
    assert find(world).status_code == 502 and sent == []


def test_filters_and_mixes_results(world, tavily):
    _, answers = tavily
    FakeLLM.overrides["search_words"] = lambda p: {"searches": ["one", "two"]}
    first = ["https://a.com/1", "https://www.a.com/1/", "https://a.com/2", "https://a.com/3", "javascript:alert(1)"]
    second = [
        "https://www.youtube.com/watch?v=1",
        "https://in.linkedin.com/x",
        "http://localhost/a",
        "https://b.com/1",
    ]
    answers += [httpx.Response(200, json={"results": [result(u) for u in urls]}) for urls in (first, second)]
    links = find(world).json()["links"]
    assert [x["url"] for x in links] == ["https://a.com/1", "https://a.com/2", "https://b.com/1"]
    assert links[0]["site"] == "a.com" and links[0]["text"] == "Some text"


@pytest.mark.parametrize(
    "answer, message",
    [
        (httpx.Response(401), "TAVILY_API_KEY"),
        (httpx.Response(432), "limit"),
        (httpx.Response(500), "problem (500)"),
        (httpx.Response(200, text="oops"), "problem (200)"),
    ],
)
def test_search_problems_are_explained(world, tavily, answer, message):
    tavily[1].append(answer)
    r = find(world)
    assert r.status_code == 502 and message in r.json()["detail"]


def test_who_can_search(world, monkeypatch):
    assert find(world, world.join("viewer@example.com", "viewer")).status_code == 403
    assert find(world, world.join("editor@example.com", "editor")).status_code == 200
    world.owner.get("/api/auth/me")
    from tests.conftest import Person

    assert find(world, Person("stranger@example.com")).status_code == 404
    # With real AI but no search key, the button is hidden and the API refuses.
    assert world.owner.get("/api/config").json()["find_links"] is True
    monkeypatch.setattr(type(get_settings()), "use_gemini", property(lambda s: True))
    assert world.owner.get("/api/config").json()["find_links"] is False
    assert find(world).status_code == 409
