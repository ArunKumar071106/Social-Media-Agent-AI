from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select, text, update

from app.config import get_settings
from app.db import SessionLocal, engine
from app.deletion import clean_up
from app.graphs import runner
from app.models import (
    AuditLog,
    Brand,
    Insight,
    LearnedWeight,
    Metric,
    OAuthGrant,
    PlatformConnection,
    Publication,
    User,
    now,
)
from app.platforms.linkedin import LinkedInAdapter
from app.publishing import service
from app.workers import tasks
from tests.fake_linkedin import PAGE, State
from tests.test_linkedin import AGREED, PNG, approved, configured, connect, consent, go, reload, server  # noqa: F401


def org_of(world):
    with SessionLocal() as db:
        return db.get(Brand, world.brand_id).organization_id


def count(model, *where) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model).where(*where))


def everything() -> str:
    """Every row of every table, as text."""
    with engine.connect() as conn:
        tables = conn.scalars(text("select tablename from pg_tables where schemaname = 'public'")).all()
        return "\n".join(str(conn.scalar(text(f'select json_agg(t) from "{t}" t'))) for t in tables)


def test_linkedin_needs_consent_first(world):
    path = f"/api/brands/{world.brand_id}/linkedin/connect"
    for body in ({**AGREED, "agreed": False}, {**AGREED, "version": "old"}):
        assert world.owner.post(path, json=body).status_code == 422
    assert world.owner.get(path).status_code == 405
    assert count(AuditLog, AuditLog.action == "linkedin_consent") == 0
    consent(world)
    assert count(AuditLog, AuditLog.action == "linkedin_consent", AuditLog.user_id.is_not(None)) == 1


def test_delete_linkedin_data(world):
    connect(world)
    v, waiting = approved(world), approved(world)
    assert go(world, v) == "published"
    tasks.refresh_metrics(str(world.brand_id), "insights")
    consent(world)  # an unfinished second sign-in
    assert "urn:li:share" in everything() and count(Metric) and count(LearnedWeight) and count(Insight)

    path = f"/api/brands/{world.brand_id}/linkedin/data"
    assert world.join("approver@example.com", "approver").delete(path).status_code == 403
    assert world.owner.delete(path).json() == {"withdrawn": 1}
    left = everything()
    for trace in ("urn:li:", "CodeDock Test Page", "linkedin.com/feed"):
        assert trace not in left
    assert not (count(Metric) or count(LearnedWeight) or count(Insight) or count(OAuthGrant))
    assert reload(world, v)["status"] == "published" and reload(world, waiting)["status"] == "in_review"
    assert world.owner.delete(path).status_code == 200  # also works once disconnected


def test_results_deleted_during_a_refresh_stay_deleted(world, monkeypatch):
    connect(world)
    assert go(world, approved(world)) == "published"
    original = LinkedInAdapter.metrics

    def slow(self, *args):
        numbers = original(self, *args)
        assert world.owner.delete(f"/api/brands/{world.brand_id}/linkedin/data").status_code == 200
        return numbers

    monkeypatch.setattr(LinkedInAdapter, "metrics", slow)
    assert service.collect_metrics(world.brand_id) == 0
    assert count(Metric) == 0


def test_delete_client_leaves_nothing_behind_and_others_untouched(world):
    other = world.add_brand("Other client", "owner@example.com")
    world.join("only-here@example.com", "editor")
    connect(world)
    assert go(world, approved(world)) == "published"
    asset = world.owner.post(f"/api/brands/{world.brand_id}/media", files={"file": ("a.png", PNG)}).json()
    file = Path(get_settings().local_media_dir) / str(world.brand_id) / asset["id"]
    assert file.exists() and str(world.brand_id) in everything()

    path = f"/api/orgs/{org_of(world)}/delete"
    assert world.owner.post(path, json={"confirm": "Other client"}).status_code == 422
    assert world.join("approver@example.com", "approver").post(path, json={"confirm": "CodeDock"}).status_code == 403
    assert world.owner.post(path, json={"confirm": "codedock"}).status_code == 200
    left = everything()
    for trace in (str(world.brand_id), "only-here@example.com", "Grow awareness", "urn:li:"):
        assert trace not in left
    assert not file.exists()
    with engine.connect() as conn:
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            assert conn.scalar(text(f"select count(*) from {table}")) == 0
    assert [b["id"] for b in world.owner.get("/api/brands").json()] == [str(other)]


def test_client_is_not_deleted_while_publishing(world):
    v = approved(world)
    world.owner.put(f"/api/variants/{v['id']}/schedule", json={"publish_now": True})
    assert not isinstance(service._claim(v["id"]), str)
    r = world.owner.post(f"/api/orgs/{org_of(world)}/delete", json={"confirm": "CodeDock"})
    assert r.status_code == 409


def test_storage_failure_keeps_the_client(world, monkeypatch):
    world.owner.post(f"/api/brands/{world.brand_id}/media", files={"file": ("a.png", PNG)})
    monkeypatch.setattr("app.storage.LocalStorage.delete", lambda self, key: (_ for _ in ()).throw(OSError("down")))
    with pytest.raises(OSError):
        world.owner.post(f"/api/orgs/{org_of(world)}/delete", json={"confirm": "CodeDock"})
    assert world.owner.get("/api/brands").json()


def test_client_deleted_while_agents_work(world, monkeypatch):
    def deleted_midway(*_):
        assert world.owner.post(f"/api/orgs/{org_of(world)}/delete", json={"confirm": "CodeDock"}).status_code == 200
        raise RuntimeError("the post is gone")

    monkeypatch.setattr(runner, "_advance", deleted_midway)
    world.owner.post(
        f"/api/brands/{world.brand_id}/campaigns",
        json={"goal": "Grow awareness", "platforms": ["x"], "post_count": 1},
    )
    world.work()


def test_close_account(world):
    me = {"confirm": "owner@example.com"}
    r = world.owner.post("/api/account/delete", json=me)
    assert r.status_code == 409 and "only owner of CodeDock" in r.json()["detail"]
    connect(world)
    v = approved(world)
    kept = world.item(platforms=["x"])["variants"][0]
    assert world.approve(kept).status_code == 200
    second = world.join("second@example.com", "owner")
    assert world.owner.post("/api/account/delete", json={"confirm": "wrong"}).status_code == 422
    cookies = dict(world.owner.http.cookies)
    assert world.owner.post("/api/account/delete", json=me).status_code == 200

    # A copied session cookie is useless too.
    world.owner.http.cookies.update(cookies)
    assert world.owner.get("/api/auth/me").status_code == 401
    assert "owner@example.com" not in everything()
    # Their LinkedIn access is gone, so approvals for that Page are too. Other approvals stand, without a name.
    assert count(PlatformConnection, PlatformConnection.tokens != "") == 0
    assert second.get(f"/api/content/{v['item_id']}").json()["variants"][0]["status"] == "in_review"
    after = second.get(f"/api/content/{kept['item_id']}").json()["variants"][0]
    assert after["status"] == "approved" and "example.com" not in after["approval"]["by"]


def test_account_without_records_is_removed(world):
    world.join("viewer@example.com", "viewer").post("/api/account/delete", json={"confirm": "viewer@example.com"})
    assert count(User) == 1


def test_hourly_clean_up(world):
    connect(world)
    v = approved(world)
    assert go(world, v) == "published"
    tasks.refresh_metrics(str(world.brand_id), "insights")
    consent(world)
    clean_up()
    assert count(OAuthGrant) == 1 and count(Metric) and count(LearnedWeight)
    with engine.connect() as conn:
        kept = conn.scalar(text("select count(*) from checkpoints"))
    assert kept  # memory of live posts stays
    with SessionLocal() as db:
        db.execute(update(OAuthGrant).values(created_at=now() - timedelta(minutes=16)))
        db.execute(update(Metric).values(collected_at=now() - timedelta(days=366)))
        db.commit()
    clean_up()
    assert not (count(OAuthGrant) or count(Metric) or count(LearnedWeight) or count(Insight))
    assert count(Publication) == 1 and State.posts[0]["author"] == PAGE
