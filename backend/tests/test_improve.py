import pytest

from app.llm.fake import FakeLLM


def ask(world, v, field="text", person=None, **changes):
    body = {"field": field, "content": v["content"]} | changes
    return (person or world.owner).post(f"/api/variants/{v['id']}/improve", json=body)


def test_a_suggestion_changes_nothing_until_saved(world):
    v = world.item()["variants"][0]
    assert world.approve(v).status_code == 200
    draft = v["content"] | {"text": "Unsaved words"}
    r = ask(world, v, content=draft, wish="shorter")
    assert r.json() == {"value": "Start small. Unsaved words", "problems": []}
    prompt = FakeLLM.calls[-1]
    assert prompt.context["wish"] == "shorter" and "research" in prompt.untrusted
    after = next(x for x in world.reload(v["item_id"])["variants"] if x["id"] == v["id"])
    assert (after["status"], after["content"], after["content_hash"]) == ("approved", v["content"], v["content_hash"])


def test_hashtags_are_cleaned(world):
    v = world.item()["variants"][0]
    FakeLLM.overrides["improve"] = lambda p: {"hashtags": ["#RAG", "RAG", " ", "a,b"]}
    assert ask(world, v, "hashtags").json()["value"] == ["RAG", "a b"]


def test_problems_are_shown(world):
    v = next(x for x in world.item()["variants"] if x["platform"] == "x")
    FakeLLM.overrides["improve"] = lambda p: {"text": "A game-changer " + "a" * 300}
    assert len(ask(world, v).json()["problems"]) == 2
    FakeLLM.overrides["improve"] = lambda p: {"text": " "}
    assert ask(world, v).status_code == 502


@pytest.mark.parametrize("field", ["visual_brief", "title"])
def test_only_parts_the_platform_has(world, field):
    assert ask(world, world.item()["variants"][0], field).status_code == 422


def test_viewers_cannot_ask(world):
    v = world.item()["variants"][0]
    assert ask(world, v, person=world.join("v@example.com", "viewer")).status_code == 403
