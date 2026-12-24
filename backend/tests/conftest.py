import os

os.environ |= {
    "ENV": "test",
    "LLM_MODE": "fake",
    "STORAGE": "local",
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://smm:smm@localhost:5432/smm_test"),
}

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.api.brands import create_brand
from app.config import get_settings
from app.db import SessionLocal, engine
from app.llm.fake import FakeLLM
from app.main import app
from app.migrate import migrate
from app.models import Brand, Membership, Organization, User
from app.storage import get_storage
from app.workers import tasks


@pytest.fixture(scope="session", autouse=True)
def database():
    with engine.begin() as conn:
        conn.execute(text("drop schema public cascade"))
        conn.execute(text("create schema public"))
    migrate()


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    """Empty tables, and a queue that records jobs instead of sending them."""
    with engine.begin() as conn:
        conn.execute(text("truncate users, organizations cascade"))
    FakeLLM.overrides, FakeLLM.calls = {}, []
    monkeypatch.setattr(get_settings(), "local_media_dir", str(tmp_path))
    get_storage.cache_clear()
    queue: list[tuple[str, tuple]] = []
    record = lambda task, *args: queue.append((task.name.rsplit(".", 1)[1], args))  # noqa: E731
    for module in (
        "app.workers.tasks",
        "app.api.content",
        "app.api.campaigns",
        "app.api.analytics",
        "app.api.website",
    ):
        monkeypatch.setattr(f"{module}.enqueue", record)
    return queue


class Person:
    """A signed-in browser."""

    def __init__(self, email: str):
        self.http = TestClient(app)
        assert self.http.post("/api/auth/dev-login", json={"email": email}).status_code == 200
        self.http.headers["x-csrf-token"] = self.http.get("/api/auth/me").json()["csrf"]
        self.get, self.post, self.put, self.delete = (
            self.http.get,
            self.http.post,
            self.http.put,
            self.http.delete,
        )


class World:
    def __init__(self, queue):
        self.queue = queue
        self.owner = Person("owner@example.com")
        self.brand_id = self.add_brand("CodeDock", "owner@example.com")

    def add_brand(self, name: str, owner: str) -> uuid.UUID:
        with SessionLocal() as db:
            user = db.scalars(select(User).where(User.email == owner)).one()
            org = Organization(name=name)
            db.add(org)
            db.flush()
            db.add(Membership(organization_id=org.id, user_id=user.id, role="owner"))
            brand = create_brand(
                db, org.id, name, "Asia/Kolkata", topics=["AI tools", "Productivity"], banned_words=["game-changer"]
            )
            db.commit()
            return brand.id

    def join(self, email: str, role: str) -> Person:
        with SessionLocal() as db:
            org = db.get(Brand, self.brand_id).organization_id
        assert self.owner.put(f"/api/orgs/{org}/members", json={"email": email, "role": role}).status_code == 200
        return Person(email)

    def work(self) -> None:
        """Run queued jobs until none are left, like a worker would."""
        while self.queue:
            name, args = self.queue.pop(0)
            getattr(tasks, name)(*(str(a) for a in args))

    def campaign(self, posts=1, platforms=("linkedin", "x")) -> dict:
        r = self.owner.post(
            f"/api/brands/{self.brand_id}/campaigns",
            json={
                "goal": "Grow awareness",
                "platforms": list(platforms),
                "post_count": posts,
                "links": ["https://example.com/report"],
            },
        )
        assert r.status_code == 201, r.text
        self.work()
        return self.owner.get(f"/api/campaigns/{r.json()['id']}").json()

    def item(self, **kw) -> dict:
        return self.reload(self.campaign(**kw)["items"][0]["id"])

    def reload(self, item_id) -> dict:
        return self.owner.get(f"/api/content/{item_id}").json()

    def approve(self, variant: dict, person: Person | None = None):
        body = {"content_hash": variant["content_hash"]}
        return (person or self.owner).post(f"/api/variants/{variant['id']}/approve", json=body)


@pytest.fixture
def world(clean):
    return World(clean)
