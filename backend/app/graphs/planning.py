"""Planning graph, one run per campaign: Research, then Strategy, then content items."""

import uuid
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import delete, select

from app.agents import research, strategy
from app.agents.analytics import learned_weights
from app.agents.runs import agent_run
from app.db import transaction
from app.graphs.context import brand_context, research_context
from app.models import Campaign, CampaignStatus, ContentItem, ResearchFinding


class PlanningState(TypedDict):
    campaign_id: str


def _load(state: PlanningState) -> dict:
    with transaction() as db:
        c = db.get(Campaign, uuid.UUID(state["campaign_id"]))
        return {
            "id": c.id,
            "brand_id": c.brand_id,
            "goal": c.goal,
            "links": [link["url"] for link in c.links],
            "notes": c.notes,
            "platforms": c.platforms,
            "count": c.post_count,
            "summary": c.summary,
            "brand": brand_context(db, c.brand, exclude_campaign=c.id),
            "findings": research_context(db, c.id),
            "learned": {k: v["weight"] for k, v in learned_weights(db, c.brand_id, "pillar").items()},
        }


def research_node(state: PlanningState) -> dict:
    c = _load(state)
    with agent_run("research", c["brand_id"], c["id"]) as llm:
        result = research.run(llm, c["brand"], c["goal"], c["platforms"], c["links"], c["notes"])
    with transaction() as db:
        db.execute(delete(ResearchFinding).where(ResearchFinding.campaign_id == c["id"]))
        db.add_all(ResearchFinding(campaign_id=c["id"], **f) for f in result["findings"])
        campaign = db.get(Campaign, c["id"])
        campaign.summary, campaign.timing_hints = result["summary"], result["timing_hints"]
        campaign.links = result["links"]
    return {}


def strategy_node(state: PlanningState) -> dict:
    c = _load(state)
    with agent_run("strategy", c["brand_id"], c["id"]) as llm:
        notes = {"summary": c["summary"], "findings": c["findings"]}
        plan = strategy.run(llm, c["brand"], c["goal"], c["count"], notes, c["learned"])
    with transaction() as db:
        campaign = db.get(Campaign, c["id"], with_for_update=True)
        campaign.plan = {"rationale": plan["rationale"], "not_chosen": plan["not_chosen"]}
        campaign.status = CampaignStatus.PLANNED
        # A repeated run must not create the posts twice.
        if not db.scalar(select(ContentItem.id).where(ContentItem.campaign_id == c["id"]).limit(1)):
            db.add_all(
                ContentItem(
                    brand_id=c["brand_id"],
                    campaign_id=c["id"],
                    position=n,
                    platforms=c["platforms"],
                    **topic,
                )
                for n, topic in enumerate(plan["chosen"])
            )
    return {}


def build(checkpointer):
    graph = StateGraph(PlanningState)
    graph.add_node("research", research_node)
    graph.add_node("strategy", strategy_node)
    graph.add_edge(START, "research")
    graph.add_edge("research", "strategy")
    graph.add_edge("strategy", END)
    return graph.compile(checkpointer=checkpointer)
