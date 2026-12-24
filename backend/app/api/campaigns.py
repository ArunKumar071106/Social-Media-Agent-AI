import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import search
from app.agents.runs import agent_run
from app.api.content import item_summary
from app.db import get_db
from app.graphs.context import research_context
from app.llm.base import LLMError, explain
from app.models import AgentRun, Campaign, CampaignStatus, ContentItem, Role, User
from app.schemas import CampaignCreate, FindLinks
from app.security import current_user, require_brand, require_campaign
from app.workers.tasks import enqueue, plan_campaign

router = APIRouter(prefix="/api", tags=["campaigns"])


def campaign_json(c: Campaign) -> dict:
    keys = (
        "id",
        "brand_id",
        "goal",
        "links",
        "notes",
        "platforms",
        "post_count",
        "status",
        "summary",
        "plan",
        "error",
        "created_at",
    )
    return {k: getattr(c, k) for k in keys}


@router.get("/brands/{brand_id}/campaigns")
def list_campaigns(brand_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_brand(db, user, brand_id)
    rows = select(Campaign).where(Campaign.brand_id == brand_id).order_by(Campaign.created_at.desc()).limit(100)
    return [campaign_json(c) for c in db.scalars(rows)]


@router.post("/brands/{brand_id}/campaigns", status_code=201)
def create_campaign(
    brand_id: uuid.UUID,
    body: CampaignCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    require_brand(db, user, brand_id, Role.EDITOR)
    campaign = Campaign(brand_id=brand_id, created_by=user.id, **body.model_dump(exclude={"links"}))
    campaign.links = [{"url": url, "read": None} for url in body.links]
    db.add(campaign)
    db.commit()
    enqueue(plan_campaign, campaign.id)
    return campaign_json(campaign)


@router.post("/brands/{brand_id}/find-links")
def find_links(
    brand_id: uuid.UUID, body: FindLinks, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    """Suggestions only. The agents read nothing until a person starts a campaign with the links they kept."""
    brand = require_brand(db, user, brand_id, Role.EDITOR)
    if not search.available():
        raise HTTPException(409, "Finding links is not set up. Add TAVILY_API_KEY to .env.")
    names, timezone = [brand.name, brand.organization.name], brand.timezone
    db.rollback()  # do not hold a connection while waiting for other services
    try:
        with agent_run("search", brand_id, quick=True) as llm:
            return search.find_links(llm, names, body.goal)
    except (search.SearchFailed, LLMError) as exc:
        raise HTTPException(502, explain(exc, timezone)) from exc


@router.get("/campaigns/{campaign_id}")
def get_campaign(campaign_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    campaign = require_campaign(db, user, campaign_id)
    items = db.scalars(
        select(ContentItem)
        .where(ContentItem.campaign_id == campaign_id)
        .options(selectinload(ContentItem.variants))
        .order_by(ContentItem.position)
    )
    runs = db.scalars(select(AgentRun).where(AgentRun.campaign_id == campaign_id).order_by(AgentRun.started_at))
    keys = (
        "id",
        "agent",
        "item_id",
        "status",
        "model",
        "input_tokens",
        "output_tokens",
        "started_at",
        "finished_at",
        "error",
    )
    return {
        **campaign_json(campaign),
        "research": research_context(db, campaign_id),
        "items": [item_summary(i) for i in items],
        "runs": [{k: getattr(r, k) for k in keys} for r in runs],
    }


@router.post("/campaigns/{campaign_id}/retry")
def retry_campaign(campaign_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    campaign = require_campaign(db, user, campaign_id, Role.EDITOR)
    if campaign.status != CampaignStatus.FAILED:
        raise HTTPException(409, "This campaign has not failed")
    campaign.status, campaign.error = CampaignStatus.QUEUED, ""
    db.commit()
    enqueue(plan_campaign, campaign_id)
    return {"ok": True}
