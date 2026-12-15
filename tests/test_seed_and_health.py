"""Tests for health endpoint, static frontend serving, and idempotent seeding."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.db import get_session_factory
from backend.models import Item, User
from backend.services.seed import seed_if_empty
from sqlalchemy import func, select


def test_health_and_frontend_root(client: TestClient) -> None:
    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    body = health_resp.json()
    assert body["status"] == "ok"
    assert body["items_count"] >= 8
    assert body["open_items_count"] >= 8
    assert body["pending_claims_count"] >= 1

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "text/html" in root_resp.headers["content-type"]
    assert "Smart Campus Lost" in root_resp.text


def test_seed_is_idempotent(client: TestClient) -> None:
    session_factory = get_session_factory()
    with session_factory() as db:
        users_before = db.scalar(select(func.count(User.id)))
        items_before = db.scalar(select(func.count(Item.id)))
        assert users_before >= 3
        assert items_before >= 8
        ran_again = seed_if_empty(db)
        assert ran_again is False
        users_after = db.scalar(select(func.count(User.id)))
        items_after = db.scalar(select(func.count(Item.id)))
        assert users_after == users_before
        assert items_after == items_before
