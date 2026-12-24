import subprocess
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, update

from app.agents import analytics
from app.db import SessionLocal
from app.llm.fake import FakeLLM
from app.models import Brand, LearnedWeight, Metric, Publication
from app.workers import tasks


def approve_all(world, item):
    for v in item["variants"]:
        assert world.approve(v).status_code == 200


def test_campaign_to_analytics(world):
    campaign = world.campaign(posts=2)
    assert campaign["status"] == "planned" and len(campaign["items"]) == 2
    assert {r["agent"] for r in campaign["runs"]} == {
        "research", "strategy", "creation", "optimization", "adaptation", "quality",
    }  # fmt: skip
    item = world.reload(campaign["items"][0]["id"])
    assert item["status"] == "in_review"
    drafts = item["optimization"]["draft_scores"]
    assert set(drafts) == {"seo", "aeo", "geo"} and all(len(d) == 2 for d in drafts.values())
    assert item["research"][0]["sources"][0]["url"].startswith("https://")

    approve_all(world, item)
    world.work()
    item = world.reload(item["id"])
    assert item["status"] == "completed"
    v = item["variants"][0]
    assert len(v["time_suggestions"]) == 3 and v["publish_at"] is None  # suggested, never chosen for you

    local = (datetime.now(ZoneInfo("Asia/Kolkata")) + timedelta(days=1)).replace(tzinfo=None, microsecond=0)
    r = world.owner.put(f"/api/variants/{v['id']}/schedule", json={"local_time": local.isoformat()})
    assert datetime.fromisoformat(r.json()["publish_at"]) == local.replace(tzinfo=ZoneInfo("Asia/Kolkata"))
    tasks.publish_due()
    assert world.queue == []  # not due yet

    world.owner.put(f"/api/variants/{v['id']}/schedule", json={"publish_now": True})
    world.work()
    data = world.owner.get(f"/api/brands/{world.brand_id}/analytics").json()
    assert data["simulated"] is True and data["totals"]["posts"] == 1 and data["insights"]
    assert world.owner.get(f"/api/brands/{world.brand_id}/dashboard").json()["counts"]["published"] == 1


def test_paused_graph_resumes_in_another_process(world):
    item = world.item()
    approve_all(world, item)
    world.queue.clear()
    code = f"import uuid; from app.graphs.runner import advance_item; advance_item(uuid.UUID('{item['id']}'))"
    subprocess.run([sys.executable, "-c", code], check=True)
    assert world.reload(item["id"])["status"] == "completed"


def test_request_changes_reaches_the_writer(world):
    item = world.item()
    world.approve(item["variants"][0])
    for round_ in ("Make it shorter", "Mention pricing"):  # once while paused, once after completion
        r = world.owner.post(f"/api/content/{item['id']}/request-changes", json={"notes": round_})
        assert r.status_code == 200
        world.work()
        written = [c for c in FakeLLM.calls if c.task == "creation"][-1]
        assert round_ in written.context["notes_to_address"]
        item = world.reload(item["id"])
        assert item["status"] == "in_review"
        assert all(v["approval"] is None and v["status"] == "in_review" for v in item["variants"])
        approve_all(world, item)
        world.work()
        item = world.reload(item["id"])
        assert item["status"] == "completed"


def test_quality_retries_stop_and_a_person_sees_the_problem(world):
    problem = {"platform": "x", "quote": "90%", "problem": "no source", "severity": "error"}
    FakeLLM.overrides = {"qa": lambda p: {"issues": [problem]}}
    item = world.item()
    assert len([c for c in FakeLLM.calls if c.task == "creation"]) == 3
    assert item["status"] == "in_review"
    x = next(v for v in item["variants"] if v["platform"] == "x")
    assert x["qa"]["passed"] is False and x["blocking"] == []


def test_failure_is_visible_and_resumes_where_it_stopped(world):
    def broken(prompt):
        raise RuntimeError("model unavailable")

    FakeLLM.overrides = {"adaptation": broken}
    item = world.item()
    assert item["status"] == "failed" and "model unavailable" in item["error"]
    FakeLLM.overrides = {}
    FakeLLM.calls.clear()
    world.owner.post(f"/api/content/{item['id']}/retry")
    world.work()
    assert world.reload(item["id"])["status"] == "in_review"
    assert "creation" not in {c.task for c in FakeLLM.calls}  # finished steps are not paid for twice


def test_planning_failure_can_be_retried(world):
    def broken(prompt):
        raise RuntimeError("no quota")

    FakeLLM.overrides = {"strategy": broken}
    campaign = world.campaign()
    assert campaign["status"] == "failed" and "no quota" in campaign["error"]
    FakeLLM.overrides = {}
    world.owner.post(f"/api/campaigns/{campaign['id']}/retry")
    world.work()
    assert len(world.owner.get(f"/api/campaigns/{campaign['id']}").json()["items"]) == 1


def test_all_rejected_ends_the_run(world):
    item = world.item()
    for v in item["variants"]:
        world.owner.post(f"/api/variants/{v['id']}/reject")
    world.work()
    assert world.reload(item["id"])["status"] == "rejected"


def test_nothing_is_learned_from_simulated_results(world):
    item = world.item(platforms=["linkedin"])
    v = world.approve(item["variants"][0]).json()
    world.owner.put(f"/api/variants/{v['id']}/schedule", json={"publish_now": True})
    FakeLLM.calls.clear()
    world.work()
    world.owner.post(f"/api/brands/{world.brand_id}/analytics/refresh")
    world.work()
    data = world.owner.get(f"/api/brands/{world.brand_id}/analytics").json()
    assert data["simulated"] is True and data["insights"]
    assert FakeLLM.calls == []  # and no requests are spent on them
    with SessionLocal() as db:
        assert db.scalars(select(LearnedWeight)).all() == []
        # Left behind by an earlier version.
        for kind, key in (("pillar", item["pillar"]), ("time_slot", "linkedin|1|3")):
            db.add(LearnedWeight(brand_id=world.brand_id, kind=kind, key=key, weight=1.5, samples=9, simulated=True))
        db.commit()
        assert analytics.learned_weights(db, world.brand_id, "pillar") == {}
        assert analytics.learned_weights(db, world.brand_id, "time_slot") == {}
    assert world.campaign()["items"][0]["utility"]["learned_factor"] == 1
    analytics.update_learning(world.brand_id, write_insights=False)
    with SessionLocal() as db:
        assert db.scalars(select(LearnedWeight)).all() == []


def test_real_results_replace_simulated_ones(world):
    items = [world.reload(i["id"]) for i in world.campaign(posts=2, platforms=["linkedin"])["items"]]
    for item in items:
        v = world.approve(item["variants"][0]).json()
        world.owner.put(f"/api/variants/{v['id']}/schedule", json={"publish_now": True})
    world.work()
    with SessionLocal() as db:
        real = db.scalars(select(Publication)).first()
        db.execute(update(Publication).where(Publication.id == real.id).values(simulated=False))
        db.add(Metric(publication_id=real.id, impressions=100, likes=10))
        db.commit()
        posts = analytics.performance(db, db.get(Brand, world.brand_id))
        assert [p["variant_id"] for p in posts] == [real.variant_id]
    analytics.update_learning(world.brand_id)
    with SessionLocal() as db:
        assert not any(w.simulated for w in db.scalars(select(LearnedWeight)))
        assert analytics.learned_weights(db, world.brand_id, "pillar")
