"""Content graph, one run per post. It pauses at `human_approval` until a person has decided.

This graph can suggest publishing times but it cannot publish: no node imports the publishing service.
"""

import uuid
from datetime import UTC, datetime
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import select

from app.agents import adaptation, creation, optimization, quality, style
from app.agents.runs import agent_run
from app.agents.suggestions import suggestions_for
from app.db import transaction
from app.graphs.context import brand_context, research_context
from app.models import ContentItem, ContentVariant, ItemStatus, VariantStatus

MAX_QA_RETRIES = 2
GATE = "human_approval"


class ContentState(TypedDict, total=False):
    item_id: str
    notes: str
    retries: int


def _load(state: ContentState) -> dict:
    with transaction() as db:
        i = db.get(ContentItem, uuid.UUID(state["item_id"]))
        return {
            "ids": (i.brand_id, i.campaign_id, i.id),
            "goal": i.campaign.goal,
            "topic": {"title": i.title, "angle": i.angle, "pillar": i.pillar, "keywords": i.keywords},
            "platforms": i.platforms,
            "master": i.master,
            "brand": brand_context(db, i.brand, exclude_campaign=i.campaign_id),
            "research": research_context(db, i.campaign_id),
            "variants": {v.platform: {"content": v.content, "media": v.media} for v in i.variants},
        }


def _save(state: ContentState, **values) -> None:
    with transaction() as db:
        item = db.get(ContentItem, uuid.UUID(state["item_id"]))
        for key, value in values.items():
            setattr(item, key, value)


def creation_node(state: ContentState) -> dict:
    _save(state, status=ItemStatus.GENERATING, pending_decision=None)
    d = _load(state)
    notes = state.get("notes", "")
    with agent_run("creation", *d["ids"]) as llm:
        master = creation.run(llm, d["brand"], d["goal"], d["topic"], d["research"], notes, d["master"])
    _save(state, master=master)
    return {}


def optimization_node(state: ContentState) -> dict:
    d = _load(state)
    with agent_run("optimization", *d["ids"]) as llm:
        result = optimization.run(llm, d["brand"], d["topic"]["keywords"], d["master"], d["research"])
    _save(state, master=result["master"], optimization=result["report"])
    return {}


def adaptation_node(state: ContentState) -> dict:
    d = _load(state)
    keywords, notes = d["topic"]["keywords"], state.get("notes", "")
    with agent_run("adaptation", *d["ids"]) as llm:
        posts = {p: adaptation.run(llm, d["brand"], p, d["master"], keywords, notes) for p in d["platforms"]}
    brand_id, _, item_id = d["ids"]
    with transaction() as db:
        existing = {
            v.platform: v
            for v in db.scalars(select(ContentVariant).where(ContentVariant.item_id == item_id).with_for_update())
        }
        for platform, content in posts.items():
            variant = existing.get(platform)
            if variant is None:
                variant = ContentVariant(brand_id=brand_id, item_id=item_id, platform=platform, content=content)
                db.add(variant)
            else:
                variant.content, variant.status, variant.qa = content, VariantStatus.DRAFT, {}
            db.flush()
            style.remember(db, variant)
    return {}


def quality_node(state: ContentState) -> Command[Literal["creation", "ready_for_review"]]:
    d = _load(state)
    with agent_run("quality", *d["ids"]) as llm:
        reports = quality.run(llm, d["brand"], d["variants"], d["research"])
    with transaction() as db:
        for v in db.scalars(select(ContentVariant).where(ContentVariant.item_id == d["ids"][2])):
            v.qa = reports[v.platform]
    errors = [
        f"{platform}: {i['message']}"
        for platform, r in reports.items()
        for i in r["issues"]
        if i["severity"] == "error"
    ]
    retries = state.get("retries", 0)
    if errors and retries < MAX_QA_RETRIES:
        # Keep the human's notes in front of the writer as well as the new problems.
        human = state.get("notes", "").split("\nQuality check:")[0]
        notes = f"{human}\nQuality check:\n" + "\n".join(errors)
        return Command(goto="creation", update={"retries": retries + 1, "notes": notes})
    return Command(goto="ready_for_review")


def ready_for_review_node(state: ContentState) -> dict:
    with transaction() as db:
        item = db.get(ContentItem, uuid.UUID(state["item_id"]), with_for_update=True)
        item.status, item.pending_decision, item.error = ItemStatus.IN_REVIEW, None, ""
        for v in item.variants:
            v.status = VariantStatus.IN_REVIEW
    return {}


def human_approval_node(
    state: ContentState,
) -> Command[Literal["creation", "scheduling", "__end__"]]:
    decision = interrupt({"item_id": state["item_id"]})
    if decision["action"] == "changes":
        return Command(goto="creation", update={"notes": decision["notes"], "retries": 0})
    if decision["action"] == "approved":
        return Command(goto="scheduling")
    _save(state, status=ItemStatus.REJECTED, pending_decision=None)
    return Command(goto=END)


def scheduling_node(state: ContentState) -> dict:
    d = _load(state)
    with agent_run("scheduling", *d["ids"]), transaction() as db:
        item = db.get(ContentItem, d["ids"][2], with_for_update=True)
        for v in item.variants:
            if v.status == VariantStatus.APPROVED:
                v.time_suggestions = suggestions_for(db, v, datetime.now(UTC))
        item.status, item.pending_decision = ItemStatus.COMPLETED, None
    return {}


def build(checkpointer):
    graph = StateGraph(ContentState)
    graph.add_node("creation", creation_node)
    graph.add_node("optimization", optimization_node)
    graph.add_node("adaptation", adaptation_node)
    graph.add_node("quality", quality_node)
    graph.add_node("ready_for_review", ready_for_review_node)
    graph.add_node(GATE, human_approval_node)
    graph.add_node("scheduling", scheduling_node)
    graph.add_edge(START, "creation")
    graph.add_edge("creation", "optimization")
    graph.add_edge("optimization", "adaptation")
    graph.add_edge("adaptation", "quality")
    graph.add_edge("ready_for_review", GATE)
    graph.add_edge("scheduling", END)
    return graph.compile(checkpointer=checkpointer)
