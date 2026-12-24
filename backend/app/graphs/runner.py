"""Moves a campaign or a post forward from wherever it stopped. Safe to call at any time, repeatedly."""

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from sqlalchemy import func, select

from app.config import get_settings
from app.db import engine, transaction
from app.graphs import content, planning
from app.llm.base import RequestFailed, explain
from app.models import Campaign, CampaignStatus, ContentItem, ItemStatus

log = logging.getLogger(__name__)
ACTIVE = (ItemStatus.QUEUED, ItemStatus.GENERATING, ItemStatus.FINALIZING)


class Busy(Exception):
    """Another worker is already on it."""


@contextmanager
def only_one(key: uuid.UUID) -> Iterator[None]:
    """A PostgreSQL advisory lock. It is released even if the worker process dies."""
    number = key.int & 0x7FFFFFFFFFFFFFFF
    with engine.connect() as conn:
        if not conn.scalar(select(func.pg_try_advisory_lock(number))):
            raise Busy(str(key))
        conn.commit()
        try:
            yield
        finally:
            conn.scalar(select(func.pg_advisory_unlock(number)))
            conn.commit()


@contextmanager
def checkpointer() -> Iterator[PostgresSaver]:
    with PostgresSaver.from_conn_string(get_settings().psycopg_url) as saver:
        yield saver


def _reason(exc: Exception, timezone: str) -> str:
    saved = " Finished work is saved, so trying again continues from here." if isinstance(exc, RequestFailed) else ""
    return (explain(exc, timezone) + saved)[:2000]


def _advance(graph, thread_id: str, first_input: dict, decision: dict | None = None) -> None:
    config = {"configurable": {"thread_id": thread_id}}
    state = graph.get_state(config)
    if not state.created_at:
        graph.invoke(first_input, config)
    elif state.next == (content.GATE,):
        if decision:
            graph.invoke(Command(resume=decision), config)
    elif state.next:
        graph.invoke(None, config)  # pick up at the step that failed or was cut off


def advance_campaign(campaign_id: uuid.UUID) -> list[uuid.UUID]:
    """Runs planning if it is still needed. Returns the posts that are ready to be written."""
    with only_one(campaign_id):
        with transaction() as db:
            campaign = db.get(Campaign, campaign_id)
            if campaign is None:
                return []
            if campaign.status in (CampaignStatus.QUEUED, CampaignStatus.PLANNING):
                campaign.status = CampaignStatus.PLANNING
            run = campaign.status == CampaignStatus.PLANNING
        if run:
            try:
                with checkpointer() as saver:
                    _advance(planning.build(saver), f"campaign-{campaign_id}", {"campaign_id": str(campaign_id)})
            except Exception as exc:
                log.exception("Planning failed for campaign %s", campaign_id)
                with transaction() as db:
                    campaign = db.get(Campaign, campaign_id)
                    if campaign:  # it may have been deleted meanwhile
                        campaign.status = CampaignStatus.FAILED
                        campaign.error = _reason(exc, campaign.brand.timezone)
                return []
        with transaction() as db:
            queued = select(ContentItem.id).where(
                ContentItem.campaign_id == campaign_id, ContentItem.status == ItemStatus.QUEUED
            )
            return list(db.scalars(queued.order_by(ContentItem.position)))


def advance_item(item_id: uuid.UUID) -> None:
    with only_one(item_id):
        with transaction() as db:
            item = db.get(ContentItem, item_id)
            if item is None or item.status not in ACTIVE:
                return
            thread, notes, decision = item.thread_id, item.review_notes, item.pending_decision
        try:
            with checkpointer() as saver:
                first = {"item_id": str(item_id), "notes": notes, "retries": 0}
                _advance(content.build(saver), thread, first, decision)
        except Exception as exc:
            log.exception("Content run failed for item %s", item_id)
            with transaction() as db:
                item = db.get(ContentItem, item_id)
                if item:  # it may have been deleted meanwhile
                    item.status, item.error = ItemStatus.FAILED, _reason(exc, item.brand.timezone)
