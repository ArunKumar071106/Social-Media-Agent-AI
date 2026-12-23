from pathlib import Path

import pytest


def start(world, **changes):
    body = {"goal": "Grow awareness", "platforms": ["x"], "post_count": 1} | changes
    return world.owner.post(f"/api/brands/{world.brand_id}/campaigns", json=body)


def finish(world, response) -> dict:
    assert response.status_code == 201, response.text
    world.work()
    return world.owner.get(f"/api/campaigns/{response.json()['id']}").json()


def test_links_and_notes_become_cited_research(world):
    good, bad = "https://example.com/report", "https://example.com/unreadable"
    c = finish(world, start(world, links=[good, bad, good], notes="Customers ask about price."))
    assert c["links"] == [{"url": good, "read": True}, {"url": bad, "read": False}]
    assert {s["url"] for f in c["research"] for s in f["sources"]} == {good, ""}
    item = world.reload(c["items"][0]["id"])
    assert not any("no sources" in i["message"] for i in item["variants"][0]["qa"]["issues"])


def test_no_sources_is_allowed_but_flagged(world):
    c = finish(world, start(world))
    assert c["status"] == "planned" and c["research"] == []
    item = world.reload(c["items"][0]["id"])
    assert any("no sources" in i["message"] for i in item["variants"][0]["qa"]["issues"])


def test_only_unreadable_links_stops_the_campaign(world):
    c = finish(world, start(world, links=["https://example.com/unreadable"]))
    assert c["status"] == "failed" and "None of the links" in c["error"] and not c["items"]


@pytest.mark.parametrize(
    "link",
    ["ftp://a.com", "javascript:alert(1)", "http://localhost/x", "https://me:pw@a.com", "https://a.com/x y", "a"],
)
def test_refuses_links_that_are_not_public_pages(world, link):
    assert start(world, links=[link]).status_code == 422


def test_too_many_links(world):
    assert start(world, links=[f"https://a.com/{n}" for n in range(11)]).status_code == 422


def test_google_search_is_not_used_anywhere():
    app = Path(__file__).parent.parent / "app"
    assert not [p for p in app.rglob("*.py") if "GoogleSearch" in p.read_text() or "google_search" in p.read_text()]
