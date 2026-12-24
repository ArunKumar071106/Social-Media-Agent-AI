"""What happens when Gemini is busy, slow or out of requests, and what trying again costs."""

import socket
from datetime import UTC, datetime
from types import SimpleNamespace as NS

import httpx
import pytest
from google import genai
from google.genai import errors, types
from sqlalchemy import func, select

from app.db import SessionLocal
from app.llm import gemini
from app.llm.base import LLMError, RequestFailed, explain
from app.llm.fake import FakeLLM
from app.llm.gemini import GeminiLLM
from app.models import AgentRun, Brand
from app.seed import seed

MAIN, FAST = "gemini-3.8-flash", "gemini-3.5-flash-lite"


def failure(code, quota="", value="20", wait=""):
    details = [
        {
            "@type": "type.googleapis.com/google.rpc.QuotaFailure",
            "violations": [{"quotaId": quota, "quotaValue": value}],
        },
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": wait},
    ]
    body = {"error": {"code": code, "message": "technical text", "status": "X", "details": details if quota else []}}
    return (errors.ClientError if code < 500 else errors.ServerError)(code, body)


DAILY = "GenerateRequestsPerDayPerProjectPerModel-FreeTier"
MINUTE = "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"
daily = failure(429, DAILY, wait="45702s")
OK = NS(text="hello", usage_metadata=None, candidates=[])


@pytest.fixture
def ask(monkeypatch):
    """Runs one request against scripted answers. Returns the outcome, the models asked and the waits."""

    def run(*script, model=MAIN, quick=False):
        clock, asked, waits = [1000.0], [], []

        def sleep(seconds):
            waits.append(round(seconds))
            clock[0] += seconds

        monkeypatch.setattr(gemini, "time", NS(monotonic=lambda: clock[0], sleep=sleep))
        monkeypatch.setattr(gemini, "random", NS(random=lambda: 0))
        answers = iter(script)

        def generate_content(model, contents, config):
            asked.append(model)
            answer = next(answers)
            if isinstance(answer, tuple):  # (seconds it took, answer)
                clock[0] += answer[0]
                answer = answer[1]
            if isinstance(answer, Exception):
                raise answer
            return answer

        llm = GeminiLLM(NS(models=NS(generate_content=generate_content)), quick=quick)
        try:
            outcome = llm._call(model, "x")[1].model
        except LLMError as exc:
            outcome = exc
        run.llm = llm
        return outcome, asked, waits

    return run


def test_a_daily_limit_is_not_asked_again(ask):
    assert ask(daily, OK) == (FAST, [MAIN, FAST], [])
    ask.llm.client.models.generate_content = lambda model, **kw: OK if model == FAST else pytest.fail("asked again")
    assert ask.llm._call(MAIN, "x")[1].model == FAST  # the next request in this step goes straight there

    exc, asked, waits = ask(daily, daily)
    assert (asked, waits) == ([MAIN, FAST], [])
    assert str(exc) == "Today's free Gemini requests are used up."


def test_short_problems_are_waited_out(ask):
    assert ask(failure(429, MINUTE, wait="7.5s"), OK) == (MAIN, [MAIN] * 2, [8])
    assert ask(failure(429, MINUTE, wait="300s"), OK) == (FAST, [MAIN, FAST], [])
    assert ask(failure(503), failure(503), OK) == (MAIN, [MAIN] * 3, [10, 20])
    assert ask(failure(503), failure(503), failure(503), OK) == (FAST, [MAIN] * 3 + [FAST], [10, 20])
    assert ask(failure(504), failure(504), OK) == (FAST, [MAIN, MAIN, FAST], [1])
    assert ask(httpx.ReadTimeout(""), OK) == (MAIN, [MAIN] * 2, [1])
    assert ask(failure(503), OK, model=FAST) == (FAST, [FAST] * 2, [10])


def test_a_real_slow_connection_is_recognised(monkeypatch):
    """The SDK decides which library makes the request, and each has its own errors."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        address = f"http://127.0.0.1:{server.getsockname()[1]}"
        client = genai.Client(api_key="x", http_options=types.HttpOptions(base_url=address))
        monkeypatch.setattr(gemini, "ANSWER_TIME", 0.2)
        monkeypatch.setattr(gemini, "MIN_TIME", 0.1)
        with pytest.raises(RequestFailed, match="in time"):
            GeminiLLM(client)._call(MAIN, "x")


def test_the_more_hopeful_message_wins(ask):
    for script in ([daily, failure(503)], [failure(503)] * 3 + [daily]):
        exc, _, _ = ask(*script)
        assert "Gemini is busy" in str(exc) and exc.resets_at is None
    exc, _, _ = ask(daily, failure(400))  # the other model does not support the request
    assert "used up" in str(exc)


def test_a_wrong_key_stops_at_once(ask):
    exc, asked, _ = ask(failure(400))
    assert asked == [MAIN] and "refused the request (400)" in str(exc)


def test_images_never_switch_model(ask):
    exc, asked, _ = ask(failure(429, DAILY, value="0"), model="gemini-nano-banana-3")
    assert asked == ["gemini-nano-banana-3"]
    assert "Turn on billing" in str(exc)


def test_buttons_give_up_before_the_web_server_does(ask):
    exc, asked, waits = ask((115, failure(504)), quick=True)
    assert asked == [MAIN] and waits == [] and "in time" in str(exc)
    assert ask(failure(503), failure(503), OK, quick=True)[2] == [3, 6]


def test_reset_time_is_shown_in_the_brands_timezone():
    exc = RequestFailed("Used up.", datetime(2026, 12, 24, 8, tzinfo=UTC))
    assert explain(exc, "Asia/Kolkata") == "Used up. The limit resets at 13:30 on 24 December (Asia/Kolkata)."
    assert explain(ValueError("x"), "Asia/Kolkata") == "x"
    assert gemini._next_reset() > datetime.now(UTC)
    assert gemini._next_reset().hour in (7, 8)


def saved_answers():
    with SessionLocal() as db:
        return db.scalar(select(func.count()).where(AgentRun.answers != {}))


def tasks():
    return [p.task for p in FakeLLM.calls]


def test_trying_again_continues_from_the_failed_link(world, monkeypatch):
    real, down = FakeLLM.read_page, ["https://example.com/two"]

    def read_page(self, prompt, url):
        if url in down:
            raise RequestFailed("Used up.", datetime(2026, 12, 24, 8, tzinfo=UTC))
        return real(self, prompt, url)

    monkeypatch.setattr(FakeLLM, "read_page", read_page)
    body = {"goal": "Grow awareness", "platforms": ["x"], "post_count": 1}
    body["links"] = ["https://example.com/one", "https://example.com/two"]
    campaign = world.owner.post(f"/api/brands/{world.brand_id}/campaigns", json=body).json()["id"]
    world.work()
    failed = world.owner.get(f"/api/campaigns/{campaign}").json()
    assert failed["status"] == "failed" and "13:30 on 24 December" in failed["error"]
    assert "Finished work is saved" in failed["error"]
    assert "answers" not in failed["runs"][0]
    assert tasks() == ["research_read"] and saved_answers() == 1

    down.clear()
    world.owner.post(f"/api/campaigns/{campaign}/retry")
    world.work()
    after = world.owner.get(f"/api/campaigns/{campaign}").json()
    assert after["status"] == "planned" and all(link["read"] for link in after["links"])
    assert tasks().count("research_read") == 2  # one for each link, not three
    assert saved_answers() == 0


def test_finished_platforms_are_not_written_twice(world):
    def down(prompt):
        raise RequestFailed("Busy.")

    FakeLLM.overrides = {"adaptation:x": down}
    item = world.campaign(platforms=("linkedin", "x"))["items"][0]
    assert item["status"] == "failed"
    FakeLLM.overrides = {}
    world.owner.post(f"/api/content/{item['id']}/retry")
    world.work()
    assert world.reload(item["id"])["status"] == "in_review"
    assert [t for t in tasks() if t.startswith("adapt")] == ["adaptation:linkedin", "adaptation:x", "adaptation:x"]
    assert saved_answers() == 0


def test_an_answer_that_caused_the_failure_is_not_reused(world):
    FakeLLM.overrides = {"strategy": lambda p: {"rationale": "", "topics": []}}
    campaign = world.campaign()
    assert campaign["status"] == "failed" and saved_answers() == 0
    FakeLLM.overrides = {}
    world.owner.post(f"/api/campaigns/{campaign['id']}/retry")
    world.work()
    assert world.owner.get(f"/api/campaigns/{campaign['id']}").json()["status"] == "planned"


@pytest.mark.parametrize(("links", "posts", "platforms"), [(2, 1, ("x",)), (0, 2, ("linkedin", "x"))])
def test_the_estimate_on_the_campaign_page_is_right(world, links, posts, platforms):
    body = {"goal": "Grow awareness", "platforms": platforms, "post_count": posts}
    body["links"] = [f"https://example.com/{n}" for n in range(links)]
    world.owner.post(f"/api/brands/{world.brand_id}/campaigns", json=body)
    world.work()
    # The same sum as `requests` in frontend/src/app/(app)/campaigns/page.tsx
    assert len(FakeLLM.calls) == links + 1 + (1 if links else 0) + posts * (6 + len(platforms))


def test_a_renamed_brand_does_not_come_back(world):
    def names():
        with SessionLocal() as db:
            return list(db.scalars(select(Brand.name)))

    with SessionLocal() as db:
        db.get(Brand, world.brand_id).name = "Renamed"
        db.commit()
    seed()
    assert names() == ["Renamed"]


def test_the_first_start_creates_a_brand():
    seed()
    seed()
    with SessionLocal() as db:
        assert list(db.scalars(select(Brand.name))) == ["CodeDock"]
