import logging
import socket
import threading
import time
from datetime import timedelta

import httpx
import pytest
import uvicorn
from cryptography.fernet import Fernet
from pydantic import ValidationError
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from app import connections
from app.api.connections import CONSENT_VERSION
from app.config import Settings, get_settings
from app.db import SessionLocal, engine
from app.llm.fake import FakeLLM
from app.models import AuditLog, ContentVariant, Metric, PlatformConnection, Publication, VariantStatus, now
from app.platforms import linkedin
from app.publishing import service
from tests.fake_linkedin import PAGE, State
from tests.fake_linkedin import app as fake_app

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32

AGREED = {"agreed": True, "version": CONSENT_VERSION}


@pytest.fixture(scope="module")
def server():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(fake_app, port=port, log_level="error"))
    threading.Thread(target=srv.run, daemon=True).start()
    while not srv.started:
        time.sleep(0.01)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True


@pytest.fixture(autouse=True)
def configured(server, monkeypatch):
    State.posts, State.uploads, State.token_requests = [], {}, []
    State.mode, State.origin = "ok", server
    for key, value in {
        "linkedin_client_id": "app-id",
        "linkedin_client_secret": "app-secret",
        "linkedin_api_url": server,
        "linkedin_auth_url": f"{server}/oauth/v2",
        "token_encryption_key": Fernet.generate_key().decode(),
    }.items():
        monkeypatch.setattr(get_settings(), key, value)


def consent(world, person=None):
    """Follow the browser through LinkedIn and back. Returns where it lands."""
    http = (person or world.owner).http
    out = http.post(f"/api/brands/{world.brand_id}/linkedin/connect", json=AGREED)
    if out.status_code != 200:
        return out
    back = httpx.get(out.json()["url"]).headers["location"]
    return http.get(back.replace(get_settings().public_url, ""), follow_redirects=False)


def connect(world) -> dict:
    grant = consent(world).headers["location"].split("grant=")[1]
    assert world.owner.get(f"/api/linkedin/grants/{grant}").json()["pages"] == [
        {"id": PAGE, "name": "CodeDock Test Page"}
    ]
    r = world.owner.post(f"/api/brands/{world.brand_id}/linkedin", json={"grant_id": grant, "account_id": PAGE})
    assert r.status_code == 200, r.text
    return r.json()


def approved(world, **changes) -> dict:
    v = world.item(platforms=["linkedin"])["variants"][0]
    if changes:
        body = {"content": {**v["content"], **changes}, "content_hash": v["content_hash"]}
        v = world.owner.put(f"/api/variants/{v['id']}", json=body).json()
    r = world.approve(v)
    assert r.status_code == 200, r.text
    return r.json()


def go(world, v) -> str:
    r = world.owner.put(f"/api/variants/{v['id']}/schedule", json={"publish_now": True})
    assert r.status_code == 200, r.text
    return service.publish_variant(v["id"])


def reload(world, v) -> dict:
    return world.reload(v["item_id"])["variants"][0]


def test_connecting_withdraws_simulated_approvals(world):
    v = approved(world)
    world.owner.put(f"/api/variants/{v['id']}/schedule", json={"publish_now": True})
    assert connect(world) == {"withdrawn": 1}
    assert service.publish_variant(v["id"]) == "skipped"
    assert State.posts == []
    after = reload(world, v)
    assert (after["status"], after["approval"], after["real_account"]) == ("in_review", None, "CodeDock Test Page")
    # A reviewer who still has the old page open must look again.
    assert world.approve(v).status_code == 409
    assert world.approve(after).status_code == 200


def test_database_itself_refuses_when_the_account_is_swapped(world):
    v = approved(world)
    with engine.begin() as conn:
        conn.execute(
            text("update platform_connections set adapter='linkedin', account_id=:a where platform='linkedin'"),
            {"a": PAGE},
        )
    with pytest.raises(IntegrityError, match="content and account"), engine.begin() as conn:
        conn.execute(text("update content_variants set status='scheduled' where id=:id"), {"id": v["id"]})
    r = world.owner.put(f"/api/variants/{v['id']}/schedule", json={"publish_now": True})
    assert r.status_code == 409


def test_real_post(world, caplog):
    caplog.set_level(logging.DEBUG)
    connect(world)
    v = approved(world, text="Ship (small) things_first #AI", hashtags=["Dev_Tools"])
    assert go(world, v) == "published"
    assert State.posts[0]["author"] == PAGE
    assert State.posts[0]["commentary"] == (
        "Ship \\(small\\) things\\_first {hashtag|\\#|AI}\n\n{hashtag|\\#|Dev\\_Tools}"
    )
    p = reload(world, v)["publication"]
    assert p["simulated"] is False and p["url"].endswith("urn:li:share:1/")
    for secret in ("good-token", "refresh-me", "app-secret"):
        assert secret not in caplog.text
    with SessionLocal() as db:
        stored = db.scalar(select(PlatformConnection.tokens).where(PlatformConnection.platform == "linkedin"))
        details = str([a.detail for a in db.scalars(select(AuditLog))])
    assert stored and "good-token" not in stored and "good-token" not in details
    assert "token" not in world.owner.get(f"/api/brands/{world.brand_id}/connections").text


def test_image_is_the_approved_one(world, tmp_path):
    connect(world)
    v = world.item(platforms=["linkedin"])["variants"][0]
    media = f"/api/brands/{world.brand_id}/media"
    asset = world.owner.post(media, files={"file": ("a.png", PNG)}).json()
    body = {
        "content": v["content"],
        "content_hash": v["content_hash"],
        "media": [{"id": asset["id"], "alt": "A chart"}],
    }
    v = world.approve(world.owner.put(f"/api/variants/{v['id']}", json=body).json()).json()
    file = tmp_path / str(world.brand_id) / asset["id"]
    file.write_bytes(PNG + b"swapped")
    assert go(world, v) == "failed"
    assert State.posts == []
    file.write_bytes(PNG)
    State.mode = "upload_fails"
    assert go(world, v) == "failed"
    State.mode = "ok"
    assert go(world, v) == "published"
    assert State.uploads == {"urn:li:image:1": PNG}
    assert State.posts[0]["content"]["media"] == {"id": "urn:li:image:1", "altText": "A chart"}


def test_unsupported_media_is_stopped_at_approval(world):
    v = world.item(platforms=["linkedin"])["variants"][0]
    mp4 = b"\0\0\0\x18ftypmp42" + b"0" * 32
    asset = world.owner.post(f"/api/brands/{world.brand_id}/media", files={"file": ("a.mp4", mp4)}).json()
    body = {"content": v["content"], "content_hash": v["content_hash"], "media": [{"id": asset["id"]}]}
    v = world.owner.put(f"/api/variants/{v['id']}", json=body).json()
    assert v["blocking"] and world.approve(v).status_code == 409


def test_clear_refusal(world):
    connect(world)
    v = approved(world)
    State.mode = "refuse"
    assert go(world, v) == "failed"
    assert "Not enough permissions" in reload(world, v)["publication"]["error"]
    State.mode = "ok"
    assert go(world, v) == "published"


@pytest.mark.parametrize("mode", ["error_after_posting", "slow"])
def test_unclear_answer_is_never_retried(world, monkeypatch, mode):
    real = linkedin._client
    monkeypatch.setattr(linkedin, "_client", lambda t: _with_timeout(real(t)))
    connect(world)
    v = approved(world)
    State.mode = mode
    assert go(world, v) == "needs_attention"
    assert service.publish_variant(v["id"]) == "skipped"
    assert len(State.posts) == 1


def _with_timeout(client):
    client.timeout = 0.5
    return client


def test_unreachable_means_not_posted(world, monkeypatch):
    connect(world)
    v = approved(world)
    monkeypatch.setattr(get_settings(), "linkedin_api_url", "http://127.0.0.1:1")
    assert go(world, v) == "failed"


def test_expired_access_holds_the_post(world):
    connect(world)
    v = approved(world)
    with SessionLocal() as db:
        db.execute(update(PlatformConnection).values(token_expires_at=now() - timedelta(days=1)))
        db.commit()
    assert go(world, v) == "failed"
    assert "reconnect" in reload(world, v)["publication"]["error"]
    connect(world)  # the same Page again, so the approval still stands
    assert reload(world, v)["approval"]
    assert go(world, v) == "published"


def test_access_is_renewed_when_linkedin_allows_it(world):
    connect(world)
    soon = now() + timedelta(days=2)
    with SessionLocal() as db:
        db.execute(update(PlatformConnection).values(token_expires_at=soon))
        db.commit()
    connections.refresh_expiring()
    assert State.token_requests[-1]["refresh_token"] == "refresh-me"
    with SessionLocal() as db:
        c = db.scalars(select(PlatformConnection).where(PlatformConnection.adapter == "linkedin")).one()
        assert c.token_expires_at > soon


def test_disconnect_after_an_unclear_attempt(world):
    connect(world)
    v = approved(world)
    State.mode = "error_after_posting"
    assert go(world, v) == "needs_attention"
    assert world.owner.delete(f"/api/brands/{world.brand_id}/linkedin").status_code == 200
    with SessionLocal() as db:
        assert set(db.scalars(select(PlatformConnection.tokens))) == {""}
    r = world.owner.post(f"/api/variants/{v['id']}/resolve", json={"outcome": "not_published"})
    assert r.json()["status"] == "in_review"  # approved for the old account, not for today's


def test_account_change_while_publishing_is_refused_and_result_is_kept(world):
    connect(world)
    v = approved(world)
    world.owner.put(f"/api/variants/{v['id']}/schedule", json={"publish_now": True})
    assert not isinstance(service._claim(v["id"]), str)
    assert world.owner.delete(f"/api/brands/{world.brand_id}/linkedin").status_code == 409
    # Even if the account changes underneath, recording a live post must not fail.
    with engine.begin() as conn:
        conn.execute(text("update platform_connections set account_id='urn:li:organization:9'"))
    assert service._finish(v["id"], VariantStatus.PUBLISHED, external_id="x", published_at=now()) == "published"


def test_only_the_owner_who_started_can_finish(world):
    approver = world.join("approver@example.com", "approver")
    assert consent(world, approver).status_code == 403
    second = world.join("second@example.com", "owner")
    grant = consent(world).headers["location"].split("grant=")[1]
    body = {"grant_id": grant, "account_id": PAGE}
    assert second.post(f"/api/brands/{world.brand_id}/linkedin", json=body).status_code == 404
    other = {"grant_id": grant, "account_id": "urn:li:organization:999"}
    assert world.owner.post(f"/api/brands/{world.brand_id}/linkedin", json=other).status_code == 422
    forged = world.owner.http.get("/api/linkedin/callback?code=good-code&state=guess", follow_redirects=False)
    assert forged.headers["location"].endswith("linkedin=expired")


def test_real_results_replace_simulated_and_stay_away_from_ai(world):
    simulated = approved(world)
    assert go(world, simulated) == "published"
    connect(world)
    assert go(world, approved(world)) == "published"
    State.posts.append({})  # so the next post gets an ID with no statistics yet
    FakeLLM.calls.clear()
    from app.workers import tasks

    tasks.refresh_metrics(str(world.brand_id), "insights")
    with SessionLocal() as db:
        rows = db.execute(select(Publication.adapter, Metric.impressions, Metric.simulated).join(Metric)).all()
    assert ("linkedin", 200, False) in rows and any(a == "mock" and s for a, _, s in rows)
    data = world.owner.get(f"/api/brands/{world.brand_id}/analytics").json()
    assert data["simulated"] is False and data["totals"] == {"posts": 1, "impressions": 200, "engagements": 20}
    assert data["insights"] and FakeLLM.calls == []


def test_settings_keep_real_accounts_safe():
    base = dict(_env_file=None, linkedin_client_id="a", linkedin_client_secret="b", llm_mode="fake")
    key = Fernet.generate_key().decode()
    with pytest.raises(ValidationError, match="TOKEN_ENCRYPTION_KEY"):
        Settings(env="development", **base)
    with pytest.raises(ValidationError, match="Google sign-in"):
        Settings(env="development", token_encryption_key=key, privacy_policy_url="https://e.com", **base)
    with pytest.raises(ValidationError, match="never use the real"):
        Settings(env="test", token_encryption_key=key, **base)
    google = dict(google_client_id="g", google_client_secret="s")
    with pytest.raises(ValidationError, match="PRIVACY_POLICY_URL"):
        Settings(env="development", token_encryption_key=key, **google, **base)
    base["privacy_policy_url"] = "https://example.com/privacy"
    assert not Settings(env="development", token_encryption_key=key, **google, **base).dev_login_enabled


def test_variants_keep_their_fingerprint_without_a_real_account(world):
    v = approved(world)
    with engine.begin() as conn:
        old = conn.scalar(
            text(
                "select encode(sha256(convert_to(platform || E'\\n' || content::text || E'\\n' || media::text,"
                " 'UTF8')), 'hex') from content_variants where id = :id"
            ),
            {"id": v["id"]},
        )
    assert old == v["content_hash"]
    with SessionLocal() as db:
        assert db.get(ContentVariant, v["id"]).status == "approved"
