import pytest
from sqlalchemy import select, text

from app.agents.outputs import StyleSuggestion
from app.db import SessionLocal, engine
from app.llm.base import LLMError
from app.llm.fake import FakeLLM
from app.models import AiDraft, StyleRule
from tests.conftest import Person


def edit(world, variant, **changes):
    body = {"content": variant["content"] | changes, "content_hash": variant["content_hash"], "media": []}
    r = world.owner.put(f"/api/variants/{variant['id']}", json=body)
    assert r.status_code == 200, r.text


def edited_and_approved(world, words="Short and plain."):
    item = world.item(platforms=("linkedin",))
    edit(world, item["variants"][0], text=words)
    variant = world.reload(item["id"])["variants"][0]
    assert world.approve(variant).status_code == 200
    return item["id"], variant


def style(world, person=None):
    return (person or world.owner).get(f"/api/brands/{world.brand_id}/style").json()


def suggest(world, person=None):
    return (person or world.owner).post(f"/api/brands/{world.brand_id}/style/suggest")


def test_a_rule_counts_only_after_a_person_accepts_it(world):
    edited_and_approved(world)
    assert style(world) == {"rules": [], "new_edits": 1}
    body = suggest(world).json()
    assert body["found"] == 1 and body["new_edits"] == 0
    [rule] = body["rules"]
    assert rule["status"] == "suggested" and (rule["seen_in"], rule["of"]) == (1, 1)
    asked = next(p for p in FakeLLM.calls if p.task == "style")
    [shown] = asked.untrusted["edits"]
    assert shown["person_approved"]["text"] == "Short and plain." != shown["agent_wrote"]["text"]
    assert "visual_brief" not in shown["agent_wrote"]

    def rules_given():
        FakeLLM.calls.clear()
        world.item(platforms=("linkedin",))
        tasks = ("creation", "apply_optimization", "adaptation:linkedin")
        found = {p.task: p.context["brand"]["style_rules"] for p in FakeLLM.calls if "brand" in p.context}
        assert set(tasks) <= set(found)
        return [found[t] for t in tasks]

    assert rules_given() == [[], [], []]
    r = world.owner.put(f"/api/style-rules/{rule['id']}", json={"text": "Two lines at most.", "status": "active"})
    assert r.status_code == 200
    assert rules_given() == [["Two lines at most."]] * 3
    world.owner.put(f"/api/style-rules/{rule['id']}", json={"text": "Two lines at most.", "status": "dismissed"})
    assert rules_given() == [[], [], []]


def test_learning_never_touches_the_post_or_its_approval(world):
    item_id, before = edited_and_approved(world)
    suggest(world)
    after = world.reload(item_id)["variants"][0]
    assert after["status"] == "approved"
    assert (after["content"], after["content_hash"]) == (before["content"], before["content_hash"])


def test_only_approved_changes_to_the_words_teach(world):
    item = world.item(platforms=("linkedin",))
    assert world.approve(item["variants"][0]).status_code == 200  # approved as written
    assert style(world)["new_edits"] == 0
    edit(world, item["variants"][0], visual_brief="Another picture")
    v = world.reload(item["id"])["variants"][0]
    world.approve(v)
    assert style(world)["new_edits"] == 0  # not words people read
    edit(world, v, text="Plain.")
    assert style(world)["new_edits"] == 0  # not approved yet
    v = world.reload(item["id"])["variants"][0]
    world.approve(v)
    assert style(world)["new_edits"] == 1
    assert suggest(world).status_code == 200
    assert suggest(world).status_code == 409  # already used
    edit(world, v, text="Plainer.")
    world.approve(world.reload(item["id"])["variants"][0])
    assert style(world)["new_edits"] == 1  # a new edit counts again


def test_a_rewrite_by_the_agents_is_the_new_starting_point(world):
    item_id, _ = edited_and_approved(world)
    world.work()
    world.owner.post(f"/api/content/{item_id}/request-changes", json={"notes": "Try another angle"})
    world.work()
    v = world.reload(item_id)["variants"][0]
    assert world.approve(v).status_code == 200
    assert style(world)["new_edits"] == 0


def test_posts_from_before_this_feature_are_left_out(world):
    edited_and_approved(world)
    with engine.begin() as conn:
        conn.execute(text("delete from ai_drafts"))
    assert style(world)["new_edits"] == 0


def test_answers_without_backing_or_already_known_are_dropped(world):
    world.owner.post(f"/api/brands/{world.brand_id}/style", json={"text": "No emoji."})
    edited_and_approved(world)
    FakeLLM.overrides["style"] = lambda p: {
        "rules": [
            StyleSuggestion(rule=rule, reason="r", edits=edits).model_dump()
            for rule, edits in [
                ("no EMOJI.", [0]),
                ("Made up", [7]),
                (" ", [0]),
                ("Good\none", [0]),
                ("good one", [0]),
            ]
        ]
    }
    body = suggest(world).json()
    assert body["found"] == 1
    assert [r["text"] for r in body["rules"]] == ["No emoji.", "Good one"]


def test_a_failed_request_keeps_the_edits(world):
    edited_and_approved(world)

    def busy(_):
        raise LLMError("Gemini is busy.")

    FakeLLM.overrides["style"] = busy
    assert suggest(world).status_code == 502
    assert style(world) == {"rules": [], "new_edits": 1}


def test_dismissed_rules_are_not_suggested_again(world):
    edited_and_approved(world)
    [rule] = suggest(world).json()["rules"]
    world.owner.put(f"/api/style-rules/{rule['id']}", json={"text": rule["text"], "status": "dismissed"})
    assert style(world)["rules"] == []
    edited_and_approved(world, "Another plain one.")
    FakeLLM.overrides["style"] = lambda p: {"rules": [{"rule": rule["text"], "reason": "r", "edits": [0]}]}
    assert suggest(world).json()["found"] == 0
    # A person can still bring it back.
    world.owner.post(f"/api/brands/{world.brand_id}/style", json={"text": rule["text"]})
    assert [r["status"] for r in style(world)["rules"]] == ["active"]


def test_limits_and_duplicates(world):
    path = f"/api/brands/{world.brand_id}/style"
    for n in range(20):
        assert world.owner.post(path, json={"text": f"Rule {n}"}).status_code == 201
    assert world.owner.post(path, json={"text": "Rule 1"}).status_code == 201  # the same one again
    assert world.owner.post(path, json={"text": "One more"}).status_code == 409
    first, second = style(world)["rules"][:2]
    same = {"text": second["text"], "status": "active"}
    assert world.owner.put(f"/api/style-rules/{first['id']}", json=same).status_code == 409
    assert world.owner.post(path, json={"text": "x" * 201}).status_code == 422


@pytest.mark.parametrize("role", ["viewer", None])
def test_who_can_change_rules(world, role):
    edited_and_approved(world)
    [rule] = suggest(world).json()["rules"]
    person = world.join("other@example.com", role) if role else Person("stranger@example.com")
    denied = 403 if role else 404
    path = f"/api/brands/{world.brand_id}/style"
    assert person.get(path).status_code == (200 if role else 404)
    assert suggest(world, person).status_code == denied
    assert person.post(path, json={"text": "Mine"}).status_code == denied
    body = {"text": "Mine", "status": "active"}
    assert person.put(f"/api/style-rules/{rule['id']}", json=body).status_code == denied


def test_everything_goes_with_the_client(world):
    edited_and_approved(world)
    suggest(world)
    org = world.owner.get("/api/auth/me").json()["organizations"][0]
    r = world.owner.post(f"/api/orgs/{org['id']}/delete", json={"confirm": org["name"]})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        assert db.scalars(select(StyleRule)).all() == [] and db.scalars(select(AiDraft)).all() == []
