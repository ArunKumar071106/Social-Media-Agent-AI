"""A simulated platform. It posts nothing anywhere, and its numbers are invented."""

import math
import random
from datetime import UTC, datetime

from app.platforms.base import Account, Numbers, Post, Published

REACH = {"instagram": 900, "linkedin": 1200, "facebook": 700, "x": 1500, "youtube": 600}


class MockAdapter:
    simulated = True

    def publish(self, post: Post, account: Account) -> Published:
        return Published(external_id=f"simulated-{post.key}")

    def metrics(self, platform: str, external_id: str, published_at: datetime, account: Account) -> Numbers:
        rng = random.Random(external_id)
        hours = max((datetime.now(UTC) - published_at).total_seconds() / 3600, 0)
        # Grows quickly at first, then levels off after a few days. Starts at 20% so demos show something.
        growth = 0.2 + 0.8 * (1 - math.exp(-hours / 30))
        seen = int(REACH[platform] * rng.uniform(0.5, 2) * growth)
        rate = rng.uniform(0.02, 0.07)
        return Numbers(
            impressions=seen,
            likes=int(seen * rate * 0.7),
            comments=int(seen * rate * 0.1),
            shares=int(seen * rate * 0.08),
            clicks=int(seen * rate * 0.12),
        )
