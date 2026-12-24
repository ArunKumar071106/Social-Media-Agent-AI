from app.agents.visibility import aims, missed, score, score_post
from app.llm.fake import FakeLLM

GOOD = (
    "When should you build your own AI tools? Start with one problem that costs you time.\n\n"
    "1. Write the problem down.\n2. Test the smallest version.\n3. Ask CodeDock to review it.\n\n"
    "Small teams learn faster this way."
)
KEYS = ["AI tool", "small team", "automation"]


def marks(result, key):
    return {c["label"]: c["passed"] for c in result[key]["checks"]}


def test_a_good_post_meets_everything():
    result = score_post("linkedin", {"text": GOOD, "hashtags": ["AItools"]}, KEYS, "CodeDock", True)
    assert missed(result) == {"seo": [], "aeo": [], "geo": []}
    assert [result[k]["score"] for k in ("seo", "aeo", "geo")] == [100, 100, 100]
    assert result == score_post("linkedin", {"text": GOOD, "hashtags": ["AItools"]}, KEYS, "CodeDock", True)


def test_a_weak_post_says_what_is_missing():
    weak = "It " + "goes on and on " * 15 + "without a point. This is it."
    result = score_post("linkedin", {"text": weak, "hashtags": []}, KEYS, "CodeDock", False)
    assert result["seo"]["score"] == 0
    assert result["aeo"]["score"] == 0
    assert not marks(result, "geo")['No sentence starts with a vague word, such as "it" or "this"']


def test_checks_that_do_not_apply_are_left_out():
    x = score_post("x", {"text": "Which AI tool first?"}, KEYS, "CodeDock", True)
    assert not any("list" in label for label in marks(x, "aeo"))
    assert not any("title" in label for label in marks(x, "seo"))
    assert x["aeo"]["score"] == 100  # out of what applies
    assert any("in the title" in label for label in marks(score_post("youtube", {}, KEYS, "C", True), "seo"))
    assert score_post("x", {"text": "Hello"}, [], "CodeDock", True)["seo"]["score"] == 0  # only hashtags are left


def seo(text, keyword):
    return marks(score(text, [keyword], "B", True), "seo")


def test_keywords_are_matched_like_a_person_would():
    first = 'Main keyword "{}" in the first sentence'.format
    assert seo("Build better tools with AI.", "AI tool")[first("AI tool")]  # another order and ending
    assert not seo("Paint the wall.", "AI tool")[first("AI tool")]
    assert not seo("Start an air pump.", "ai")[first("ai")]  # never a part of a word
    assert seo("செயற்கை நுண்ணறிவு கருவி எப்போது உதவும்?", "நுண்ணறிவு கருவி")[first("நுண்ணறிவு கருவி")]
    assert not seo("AI tool. " * 6, "AI tool")["Main keyword used, but not too often"]


def test_a_decimal_is_not_a_list():
    listed = "Steps or a list that is easy to lift out"
    assert not marks(score("3.5 million people\n2.1 million teams", [], "B", True), "aeo")[listed]
    assert marks(score("✅ Plan\n✅ Build", [], "B", True), "aeo")[listed]


def test_empty_text_scores_nothing_for_what_it_says():
    result = score_post("youtube", {"title": "", "text": "  "}, KEYS, "CodeDock", False)
    assert [s["score"] for s in result.values()] == [0, 0, 0]


def test_scores_follow_edits_and_the_agents_know_the_aims(world):
    item = world.item(platforms=("linkedin",))
    v = item["variants"][0]
    before = v["visibility"]["aeo"]["score"]
    body = {"content": v["content"] | {"text": "Hello there."}, "content_hash": v["content_hash"], "media": []}
    assert world.owner.put(f"/api/variants/{v['id']}", json=body).status_code == 200
    assert world.reload(item["id"])["variants"][0]["visibility"]["aeo"]["score"] < before
    prompts = {p.task: p for p in FakeLLM.calls}
    assert "missed_checks" in prompts["optimization:geo"].context
    wanted = prompts["adaptation:linkedin"].context["aims"]
    assert "Names CodeDock" in wanted and not any("sources" in a for a in wanted)
    assert wanted == aims("linkedin", prompts["adaptation:linkedin"].context["keywords"], "CodeDock")
