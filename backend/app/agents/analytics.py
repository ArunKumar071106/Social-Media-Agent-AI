"""Analytics Agent (learning): turns results into weights that shape the next plan and schedule.

Simulated results are only shown. They are invented, so nothing is learned from them.
No results are sent to an AI provider, see app/graphs/context.py. Insights are plain rules.
"""

import uuid
from collections import defaultdict
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.agents.scheduling import slot_key
from app.db import transaction
from app.models import Brand, ContentItem, ContentVariant, Insight, LearnedWeight, Metric, Publication
from app.platforms.specs import SPECS

# With few posts, stay close to 1.0. It takes about this many posts to move half way.
PRIOR_POSTS = 5
LIMITS = (0.5, 1.5)


def engagement_rate(m: Metric) -> float:
    total = m.likes + m.comments + m.shares + m.clicks
    return total / m.impressions if m.impressions else 0.0


def performance(db: Session, brand: Brand) -> list[dict]:
    """The latest numbers for each published post. Real results replace simulated ones entirely."""
    rows = db.execute(
        select(Publication, Metric, ContentItem)
        .join(Metric, Metric.publication_id == Publication.id)
        .join(ContentVariant, ContentVariant.id == Publication.variant_id)
        .join(ContentItem, ContentItem.id == ContentVariant.item_id)
        .where(Publication.brand_id == brand.id, Publication.status == "published")
        .order_by(Publication.id, Metric.collected_at.desc())
        .ext(distinct_on(Publication.id))
    ).all()
    if any(not p.simulated for p, _, _ in rows):
        rows = [r for r in rows if not r[0].simulated]
    tz = ZoneInfo(brand.timezone)
    return [
        {
            "variant_id": p.variant_id,
            "item_id": item.id,
            "title": item.title,
            "pillar": item.pillar,
            "platform": p.platform,
            "published_at": p.published_at,
            "slot": slot_key(p.platform, p.published_at.astimezone(tz)),
            "url": p.url,
            "simulated": p.simulated,
            "impressions": m.impressions,
            "likes": m.likes,
            "comments": m.comments,
            "shares": m.shares,
            "clicks": m.clicks,
            "rate": engagement_rate(m),
        }
        for p, m, item in rows
    ]


def learn(posts: list[dict]) -> list[dict]:
    """Compare each post with its own platform's average, so big platforms do not drown small ones."""
    by_platform = defaultdict(list)
    for p in posts:
        by_platform[p["platform"]].append(p["rate"])
    average = {k: sum(v) / len(v) for k, v in by_platform.items()}
    groups = defaultdict(list)
    for p in posts:
        relative = p["rate"] / average[p["platform"]] if average[p["platform"]] else 1.0
        if p["pillar"]:
            groups[("pillar", p["pillar"])].append(relative)
        groups[("time_slot", p["slot"])].append(relative)
    weights = []
    for (kind, key), values in groups.items():
        weight = (sum(values) + PRIOR_POSTS) / (len(values) + PRIOR_POSTS)
        weight = min(max(weight, LIMITS[0]), LIMITS[1])
        weights.append({"kind": kind, "key": key, "weight": round(weight, 3), "samples": len(values)})
    return weights


def summarize(posts: list[dict], key: str) -> list[dict]:
    groups = defaultdict(list)
    for p in posts:
        groups[p[key]].append(p)
    result = [
        {
            "key": name,
            "label": SPECS[name].label if key == "platform" else name,
            "posts": len(group),
            "impressions": sum(p["impressions"] for p in group),
            "engagement_rate": round(100 * sum(p["rate"] for p in group) / len(group), 2),
        }
        for name, group in groups.items()
    ]
    return sorted(result, key=lambda r: r["engagement_rate"], reverse=True)


def update_learning(brand_id: uuid.UUID, write_insights: bool = True) -> None:
    with transaction() as db:
        # Lock before reading, so results deleted meanwhile cannot come back as something learned.
        brand = db.get(Brand, brand_id, with_for_update=True)
        posts = performance(db, brand) if brand else []
        if not posts:
            return
        simulated = posts[0]["simulated"]
        db.execute(delete(LearnedWeight).where(LearnedWeight.brand_id == brand_id))
        if not simulated:
            db.add_all(LearnedWeight(brand_id=brand_id, simulated=False, **w) for w in learn(posts))
        if write_insights:
            save_insights(db, brand_id, plain_insights(posts), simulated)


def plain_insights(posts: list[dict]) -> list[tuple[str, str]]:
    found = []
    by_topic = summarize([p for p in posts if p["pillar"]], "pillar")
    for name, rows in (("platform", summarize(posts, "platform")), ("topic", by_topic)):
        if len(rows) > 1:
            best, worst = rows[0], rows[-1]
            found.append(
                (
                    f"Best {name} so far: {best['label']}",
                    f"{best['engagement_rate']}% engagement over {best['posts']} post(s), compared with "
                    f"{worst['engagement_rate']}% for {worst['label']}.",
                )
            )
    if len(posts) < 10:
        found.append(("Too early to be sure", f"Only {len(posts)} post(s) have results so far."))
    return found


def save_insights(db: Session, brand_id: uuid.UUID, found: list[tuple[str, str]], simulated: bool) -> None:
    db.execute(delete(Insight).where(Insight.brand_id == brand_id))
    db.add_all(Insight(brand_id=brand_id, title=t, body=b, simulated=simulated) for t, b in found)


def learned_weights(db: Session, brand_id: uuid.UUID, kind: str) -> dict[str, dict]:
    rows = select(LearnedWeight).where(
        LearnedWeight.brand_id == brand_id,
        LearnedWeight.kind == kind,
        LearnedWeight.simulated.is_(False),  # earlier versions also saved simulated ones
    )
    return {w.key: {"weight": w.weight, "samples": w.samples} for w in db.scalars(rows)}
