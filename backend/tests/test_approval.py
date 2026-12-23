"""The promise: nothing is published without a person approving that exact content."""

import threading
from datetime import timedelta

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from app.db import SessionLocal, engine
from app.models import AuditLog, ContentVariant, Publication, Schedule, now
from app.platforms.base import PublishRejected
from app.platforms.mock import MockAdapter
from app.publishing import service


@pytest.fixture
def sent(monkeypatch):
    posts = []
    original = MockAdapter.publish
    monkeypatch.setattr(
        MockAdapter, "publish", lambda self, post, account: posts.append(post) or original(self, post, account)
    )
    return posts


def publish_now(world, variant):
    return world.owner.put(f"/api/variants/{variant['id']}/schedule", json={"publish_now": True})


def status(variant_id):
    with SessionLocal() as db:
        return db.get(ContentVariant, variant_id).status


def test_unapproved_or_rejected_cannot_be_scheduled(world, sent):
    v = world.item()["variants"][0]
    assert publish_now(world, v).status_code == 409
    assert world.owner.post(f"/api/variants/{v['id']}/reject").status_code == 200
    assert publish_now(world, v).status_code == 409
    assert service.publish_variant(v["id"]) == "skipped"
    assert sent == []


@pytest.mark.parametrize("new_status", ["approved", "scheduled", "publishing", "published"])
def test_database_refuses_direct_status_change(world, new_status):
    v = world.item()["variants"][0]
    with pytest.raises(IntegrityError, match="no valid human approval"), engine.begin() as conn:
        conn.execute(text("update content_variants set status = :s where id = :id"), {"s": new_status, "id": v["id"]})


def test_database_refuses_content_swap_after_approval(world):
    v = world.item()["variants"][0]
    assert world.approve(v).status_code == 200
    # Even writing the old hash by hand does not help; the database computes its own.
    with pytest.raises(IntegrityError, match="no valid human approval"), engine.begin() as conn:
        conn.execute(
            text("""update content_variants set content = '{"text": "swapped"}', content_hash = :h where id = :id"""),
            {"h": v["content_hash"], "id": v["id"]},
        )


def test_approvals_cannot_be_rewritten(world):
    v = world.item()["variants"][0]
    world.approve(v)
    with pytest.raises(IntegrityError, match="only be revoked"), engine.begin() as conn:
        conn.execute(text("update approvals set content_hash = 'x'"))


def test_editing_voids_approval_and_schedule(world, sent):
    v = world.item()["variants"][0]
    v = world.approve(v).json()
    assert publish_now(world, v).json()["status"] == "scheduled"
    body = {"content": {**v["content"], "text": "Edited later"}, "content_hash": v["content_hash"]}
    edited = world.owner.put(f"/api/variants/{v['id']}", json=body).json()
    assert (edited["status"], edited["approval"], edited["publish_at"]) == ("in_review", None, None)
    world.work()  # the publish job queued before the edit
    assert sent == []


def test_cannot_approve_a_version_you_did_not_see(world):
    v = world.item()["variants"][0]
    body = {"content": {**v["content"], "text": "Changed by a colleague"}, "content_hash": v["content_hash"]}
    assert world.owner.put(f"/api/variants/{v['id']}", json=body).status_code == 200
    assert world.approve(v).status_code == 409


def test_revoked_approval_blocks_at_the_last_moment(world, sent):
    v = world.approve(world.item()["variants"][0]).json()
    publish_now(world, v)
    with engine.begin() as conn:
        conn.execute(text("update approvals set revoked_at = now()"))
    assert service.publish_variant(v["id"]) == "blocked"
    assert status(v["id"]) == "in_review"
    assert sent == []


def test_rule_errors_block_approval(world):
    v = next(v for v in world.item()["variants"] if v["platform"] == "x")
    body = {"content": {**v["content"], "text": "a" * 281}, "content_hash": v["content_hash"]}
    v = world.owner.put(f"/api/variants/{v['id']}", json=body).json()
    r = world.approve(v)
    assert r.status_code == 409 and "limit is 280" in r.json()["detail"]


def test_roles(world):
    editor, viewer = world.join("editor@example.com", "editor"), world.join("viewer@example.com", "viewer")
    approver = world.join("approver@example.com", "approver")
    v = world.item()["variants"][0]
    assert world.approve(v, editor).status_code == 403
    assert world.approve(v, viewer).status_code == 403
    body = {"content": v["content"], "content_hash": v["content_hash"]}
    assert viewer.put(f"/api/variants/{v['id']}", json=body).status_code == 403
    approved = world.approve(v, approver).json()
    assert approved["approval"]["by"] == "approver@example.com"
    schedule = f"/api/variants/{v['id']}/schedule"
    assert editor.put(schedule, json={"publish_now": True}).status_code == 403


def test_published_once_with_two_workers(world, sent):
    v = world.approve(world.item()["variants"][0]).json()
    publish_now(world, v)
    start, results = threading.Barrier(4), []

    def worker():
        start.wait()
        results.append(service.publish_variant(v["id"]))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["published", "skipped", "skipped", "skipped"]
    assert len(sent) == 1
    with SessionLocal() as db:
        actions = set(db.scalars(select(AuditLog.action).where(AuditLog.variant_id == v["id"])))
    assert {"approved", "scheduled", "publishing", "published"} <= actions


def test_clear_failure_can_be_retried_by_a_person(world, monkeypatch, sent):
    v = world.approve(world.item()["variants"][0]).json()

    def refuse(self, post, account):
        raise PublishRejected("Account disconnected")

    with monkeypatch.context() as m:
        m.setattr(MockAdapter, "publish", refuse)
        publish_now(world, v)
        assert service.publish_variant(v["id"]) == "failed"
    assert publish_now(world, v).status_code == 200
    assert service.publish_variant(v["id"]) == "published"
    assert len(sent) == 1


def test_unclear_outcome_waits_for_a_person(world, monkeypatch):
    v = world.approve(world.item()["variants"][0]).json()

    def lost(self, post, account):
        raise TimeoutError("no answer")

    monkeypatch.setattr(MockAdapter, "publish", lost)
    publish_now(world, v)
    assert service.publish_variant(v["id"]) == "needs_attention"
    assert publish_now(world, v).status_code == 409
    r = world.owner.post(f"/api/variants/{v['id']}/resolve", json={"outcome": "not_published"})
    assert r.json()["status"] == "approved"


def test_worker_death_mid_publish_is_flagged_not_repeated(world, sent):
    v = world.approve(world.item()["variants"][0]).json()
    publish_now(world, v)
    assert not isinstance(service._claim(v["id"]), str)  # claimed, then the worker dies
    assert service.publish_variant(v["id"]) == "skipped"
    with SessionLocal() as db:
        db.execute(update(Publication).values(started_at=now() - timedelta(minutes=30)))
        db.commit()
    assert service.flag_stuck() == 1
    assert status(v["id"]) == "needs_attention"
    assert sent == []


def test_very_late_posts_go_back_to_a_person(world, sent):
    v = world.approve(world.item()["variants"][0]).json()
    publish_now(world, v)
    with SessionLocal() as db:
        db.execute(update(Schedule).values(publish_at=now() - timedelta(hours=12)))
        db.commit()
    assert service.publish_variant(v["id"]) == "missed"
    assert status(v["id"]) == "approved"
    assert sent == []
