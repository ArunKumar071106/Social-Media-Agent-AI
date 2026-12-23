"""One client must never see or touch another client's data."""

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import Person

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def test_other_clients_get_404_everywhere(world):
    item = world.item()
    v, brand = item["variants"][0], world.brand_id
    asset = world.owner.post(f"/api/brands/{brand}/media", files={"file": ("a.png", PNG)}).json()
    org = world.owner.get("/api/brands").json()[0]["organization"]["id"]
    stranger = Person("stranger@example.com")
    world.add_brand("Other client", "stranger@example.com")

    assert [b["name"] for b in stranger.get("/api/brands").json()] == ["Other client"]
    for path in (
        f"/api/brands/{brand}/campaigns",
        f"/api/brands/{brand}/review",
        f"/api/brands/{brand}/calendar",
        f"/api/brands/{brand}/analytics",
        f"/api/brands/{brand}/dashboard",
        f"/api/campaigns/{item['campaign_id']}",
        f"/api/content/{item['id']}",
        f"/api/variants/{v['id']}/suggestions",
        f"/api/media/{asset['id']}",
        f"/api/orgs/{org}/members",
    ):
        assert stranger.get(path).status_code == 404, path
    assert world.approve(v, stranger).status_code == 404
    assert stranger.post(f"/api/variants/{v['id']}/reject").status_code == 404
    assert stranger.post(f"/api/content/{item['id']}/request-changes", json={"notes": "hello"}).status_code == 404


def test_media_from_another_brand_cannot_be_attached(world):
    v = world.item()["variants"][0]
    other = world.add_brand("Second brand", "owner@example.com")
    asset = world.owner.post(f"/api/brands/{other}/media", files={"file": ("a.png", PNG)}).json()
    body = {"content": v["content"], "content_hash": v["content_hash"], "media": [{"id": asset["id"]}]}
    assert world.owner.put(f"/api/variants/{v['id']}", json=body).status_code == 422


def test_attaching_media_voids_approval(world):
    v = world.approve(world.item()["variants"][0]).json()
    asset = world.owner.post(f"/api/brands/{world.brand_id}/media", files={"file": ("a.png", PNG)}).json()
    body = {"content": v["content"], "content_hash": v["content_hash"], "media": [{"id": asset["id"]}]}
    assert world.owner.put(f"/api/variants/{v['id']}", json=body).json()["status"] == "in_review"


def test_disguised_upload_is_refused(world):
    r = world.owner.post(f"/api/brands/{world.brand_id}/media", files={"file": ("a.png", b"<script>", "image/png")})
    assert r.status_code == 415


def test_sign_in_and_csrf(world):
    assert TestClient(app).get("/api/brands").status_code == 401
    del world.owner.http.headers["x-csrf-token"]
    assert world.owner.post("/api/orgs", json={"name": "X"}).status_code == 403


def test_last_owner_cannot_leave(world):
    org = world.owner.get("/api/brands").json()[0]["organization"]["id"]
    member = world.owner.get(f"/api/orgs/{org}/members").json()[0]
    assert world.owner.delete(f"/api/orgs/{org}/members/{member['id']}").status_code == 409
    demote = {"email": member["email"], "role": "viewer"}
    assert world.owner.put(f"/api/orgs/{org}/members", json=demote).status_code == 409
