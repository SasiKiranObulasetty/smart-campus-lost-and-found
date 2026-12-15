"""Shared pytest fixtures with isolated temporary SQLite databases."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict

import pytest
from fastapi.testclient import TestClient

PROJ_DIR = Path(__file__).resolve().parent.parent
if str(PROJ_DIR) not in sys.path:
    sys.path.insert(0, str(PROJ_DIR))

from backend import db as db_module  # noqa: E402
from backend.app import app  # noqa: E402


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Provide a FastAPI TestClient backed by an isolated temp SQLite DB and upload dir."""
    db_file = tmp_path / "test_campus.db"
    upload_dir = tmp_path / "uploads"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("UPLOAD_DIR", upload_dir.as_posix())
    monkeypatch.setenv("AUTH_SECRET", "pytest-isolated-hmac-secret-key-2026")
    monkeypatch.setenv("SEED_ON_STARTUP", "true")
    monkeypatch.setenv("PBKDF2_ITERATIONS", "10000")

    db_module.configure_database(f"sqlite:///{db_file.as_posix()}")
    with TestClient(app) as test_client:
        yield test_client

    if db_module._engine is not None:
        db_module._engine.dispose()
        db_module._engine = None
        db_module._SessionLocal = None
        db_module._configured_url = None


def login_headers(client: TestClient, email: str, password: str) -> Dict[str, str]:
    """Authenticate an existing user and return Authorization header dict."""
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def student1_headers(client: TestClient) -> Dict[str, str]:
    """Authorization headers for seeded student1."""
    return login_headers(client, "student1@campus.edu", "StudentPass123!")


@pytest.fixture()
def student2_headers(client: TestClient) -> Dict[str, str]:
    """Authorization headers for seeded student2."""
    return login_headers(client, "student2@campus.edu", "StudentPass123!")


@pytest.fixture()
def staff_headers(client: TestClient) -> Dict[str, str]:
    """Authorization headers for seeded staff member."""
    return login_headers(client, "staff@campus.edu", "StaffPass123!")
