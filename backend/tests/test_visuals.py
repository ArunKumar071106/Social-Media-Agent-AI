from types import SimpleNamespace as NS

import pytest
from pydantic import BaseModel
from sqlalchemy import text

from app.api import media
from app.config import get_settings
from app.db import engine
from app.llm.base import LLMError, Prompt
from app.llm.fake import FakeLLM
from app.llm.gemini import GeminiLLM
from tests.conftest import Person

BRIEF = "A small team around a table with paper documents"


def create(world, v, person=None, brief=BRIEF):
    return (person or world.owner).post(f"/api/variants/{v['id']}/image", json={"brief": brief, "text": "post"})


def save(world, v, uses):
    body = {"content": v["content"], "content_hash": v["content_hash"], "media": uses}
    return world.owner.put(f"/api/variants/{v['id']}", json=body)


def linkedin(world, **kw):
    return next(v for v in world.item(**kw)["variants"] if v["platform"] == "linkedin")


def test_image_and_alt_text_join_the_post_when_saved(world):
    v = linkedin(world)
    made = create(world, v)
    assert made.status_code == 201 and made.json()["ai"] is True
    image = made.json()["id"]
    assert world.owner.get(f"/api/media/{image}").content.startswith(b"\x89PNG")
    assert world.reload(v["item_id"])["variants"][0]["media"] == []  # not part of the post yet
    alt = world.owner.post(f"/api/media/{image}/alt-text", json={"text": "post"}).json()["alt"]

    saved = save(world, v, [{"id": image}]).json()
    assert any("no alt text" in i["message"] for i in saved["qa"]["issues"]) and not saved["blocking"]
    saved = save(world, saved, [{"id": image, "alt": alt}]).json()
    assert saved["media"][0]["alt"] == alt and saved["media"][0]["ai"] is True
    assert not any("no alt text" in i["message"] for i in saved["qa"]["issues"])

    # Alt text is part of what a person approves.
    assert world.approve(saved).json()["status"] == "approved"
    changed = save(world, saved, [{"id": image, "alt": "Something else"}]).json()
    assert changed["status"] == "in_review" and changed["content_hash"] != saved["content_hash"]
    banned = save(world, changed, [{"id": image, "alt": "A game-changer"}]).json()
    assert banned["blocking"]


def test_files_from_before_alt_text_keep_their_approval(world):
    v = linkedin(world)
    up = world.owner.post(
        f"/api/brands/{world.brand_id}/media", files={"file": ("a.png", b"\x89PNG\r\n\x1a\n1")}
    ).json()
    saved = save(world, v, [{"id": up["id"]}]).json()
    assert set(saved["media"][0]) == {"id", "sha256", "content_type", "filename"}
    approved = world.approve(saved).json()
    again = save(world, approved, [{"id": up["id"], "alt": " "}]).json()
    assert again["status"] == "approved" and again["content_hash"] == saved["content_hash"]


def test_an_old_page_cannot_drop_images_silently(world):
    v = linkedin(world)
    body = {"content": v["content"], "content_hash": v["content_hash"], "media_ids": []}
    assert world.owner.put(f"/api/variants/{v['id']}", json=body).status_code == 422


def test_daily_limit(world, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_images_per_day", 2)
    v = linkedin(world)
    calls = len(FakeLLM.calls)
    assert [create(world, v).status_code for _ in range(4)] == [201, 201, 429, 429]
    assert len(FakeLLM.calls) == calls + 2
    with engine.begin() as conn:
        conn.execute(text("update agent_runs set started_at = started_at - interval '25 hours'"))
    assert create(world, v).status_code == 201


def test_who_and_what(world, monkeypatch):
    item = world.item(platforms=("linkedin", "youtube"))
    v = {x["platform"]: x for x in item["variants"]}
    assert create(world, v["youtube"]).status_code == 422
    assert create(world, v["linkedin"], world.join("v@example.com", "viewer")).status_code == 403
    stranger = Person("stranger@example.com")
    assert create(world, v["linkedin"], stranger).status_code == 404
    image = create(world, v["linkedin"]).json()["id"]
    assert stranger.get(f"/api/media/{image}").status_code == 404
    assert stranger.post(f"/api/media/{image}/alt-text", json={}).status_code == 404
    mp4 = b"\0\0\0\x18ftypmp42" + b"\0" * 8
    video = world.owner.post(f"/api/brands/{world.brand_id}/media", files={"file": ("a.mp4", mp4)}).json()
    assert world.owner.post(f"/api/media/{video['id']}/alt-text", json={}).status_code == 422
    # Real AI without an image model: off, so nothing is charged by surprise.
    monkeypatch.setattr(type(get_settings()), "use_gemini", property(lambda s: True))
    assert world.owner.get("/api/config").json()["create_images"] is False
    assert create(world, v["linkedin"]).status_code == 409


def test_a_bad_file_is_refused(world, monkeypatch):
    monkeypatch.setattr(media.visuals, "create", lambda *a: b"<svg/>")
    assert create(world, linkedin(world)).status_code == 502


def test_gemini_images(monkeypatch):
    monkeypatch.setattr(get_settings(), "gemini_image_model", "image-model")
    sent = []

    def client(*parts, text=None):
        reply = NS(text=text, usage_metadata=None, candidates=[NS(content=NS(parts=list(parts)))])
        return GeminiLLM(NS(models=NS(generate_content=lambda **kw: sent.append(kw) or reply)))

    part = lambda data, thought=None: NS(inline_data=NS(data=data) if data else None, thought=thought)  # noqa: E731
    llm = client(part(b"draft", True), part(b"final"), part(None))
    assert llm.create_image(Prompt("t", "Draw", {"visual_brief": "leaf"}), "4:5")[0] == b"final"
    assert sent[0]["model"] == "image-model" and "Draw" in sent[0]["contents"] and "leaf" in sent[0]["contents"]
    assert sent[0]["config"].image_config.aspect_ratio == "4:5" and not sent[0]["config"].tools
    with pytest.raises(LLMError, match="did not create"):
        client(part(b"draft", True)).create_image(Prompt("t", "Draw"), "1:1")

    class Alt(BaseModel):
        alt_text: str

    value, _ = client(text='{"alt_text": "A leaf"}').generate(Prompt("t", "x"), Alt, image=(b"jpg", "image/jpeg"))
    picture, words = sent[-1]["contents"]
    assert value.alt_text == "A leaf" and picture.inline_data.data == b"jpg" and isinstance(words, str)
