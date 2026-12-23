"""Scheduling Agent (goal + rule based): suggests times and explains them. A person always chooses."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.platforms.specs import SPECS

LEAD_TIME = timedelta(hours=2)
SPACING = timedelta(hours=3)
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def slot_key(platform: str, local: datetime) -> str:
    """Performance is learned per platform, weekday and three-hour block."""
    return f"{platform}|{local.weekday()}|{local.hour // 3}"


def suggest(
    platform: str,
    timezone: str,
    now: datetime,
    hints: list[dict],
    learned: dict[str, dict],
    taken: list[datetime],
    count: int = 3,
) -> list[dict]:
    """`learned` maps slot keys to {"weight", "samples", "simulated"}; `taken` is this platform's calendar."""
    tz = ZoneInfo(timezone)
    slots = {
        (day, hour): (1.0, "A common starting point for this platform, not yet based on your audience.")
        for day, hour in SPECS[platform].default_slots
    }
    for h in hints:
        if h["platform"] == platform:
            slots[(h["weekday"], h["hour"])] = (1.1, f"From research: {h['reason']}")
    for key, data in learned.items():
        key_platform, day, block = key.split("|")
        if key_platform == platform and data["weight"] > 1:
            slots.setdefault((int(day), int(block) * 3 + 1), (1.0, ""))

    candidates = []
    today = now.astimezone(tz).date()
    for offset in range(8):
        date = today + timedelta(days=offset)
        for (day, hour), (base, reason) in slots.items():
            local = datetime(date.year, date.month, date.day, hour, tzinfo=tz)
            if date.weekday() != day or local < now + LEAD_TIME:
                continue
            if any(abs(local - t) < SPACING for t in taken):
                continue
            score = base
            if data := learned.get(slot_key(platform, local)):
                score *= data["weight"]
                kind = "simulated " if data["simulated"] else ""
                direction = "above" if data["weight"] >= 1 else "below"
                reason = (
                    f"Your {DAYS[day]} posts around this time perform {direction} your average "
                    f"({data['samples']} {kind}post{'s' if data['samples'] != 1 else ''})."
                )
            candidates.append({"publish_at": local, "reason": reason, "score": round(score, 2)})
    best = sorted(candidates, key=lambda c: (-c["score"], c["publish_at"]))[:count]
    return [{**c, "publish_at": c["publish_at"].isoformat()} for c in best]
