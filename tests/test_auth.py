"""Tests for user registration, PBKDF2 password verification, and HMAC tokens."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_register_and_login_flow(client: TestClient) -> None:
    reg_resp = client.post(
        "/api/auth/register",
        json={
            "full_name": "Elena Vance",
            "email": "Elena.Vance@Campus.EDU",
            "campus_id": "STU-2026-9901",
            "password": "StrongPassword99!",
            "role": "student",
        },
    )
    assert reg_resp.status_code == 201, reg_resp.text
    reg_data = reg_resp.json()
    assert reg_data["user"]["email"] == "elena.vance@campus.edu"
    assert reg_data["user"]["role"] == "student"
    token = reg_data["access_token"]

    me_resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_resp.status_code == 200
    assert me_resp.json()["campus_id"] == "STU-2026-9901"

    login_resp = client.post(
        "/api/auth/login",
        json={"email": "elena.vance@campus.edu", "password": "StrongPassword99!"},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["user"]["full_name"] == "Elena Vance"


def test_duplicate_email_rejected(client: TestClient) -> None:
    resp = client.post(
        "/api/auth/register",
        json={
            "full_name": "Duplicate User",
            "email": "student1@campus.edu",
            "campus_id": "STU-0001",
            "password": "ValidPassword123!",
            "role": "student",
        },
    )
    assert resp.status_code == 409


def test_login_wrong_password_and_tampered_token(client: TestClient) -> None:
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "student1@campus.edu", "password": "WrongPassword!"},
    )
    assert bad_login.status_code == 401

    good_login = client.post(
        "/api/auth/login",
        json={"email": "student1@campus.edu", "password": "StudentPass123!"},
    )
    token = good_login.json()["access_token"]
    header, payload, sig = token.split(".")
    tampered_sig = ("A" if sig[0] != "A" else "B") + sig[1:]
    tampered_token = f"{header}.{payload}.{tampered_sig}"

    me_tampered = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {tampered_token}"}
    )
    assert me_tampered.status_code == 401

    me_missing = client.get("/api/auth/me")
    assert me_missing.status_code == 401


def test_register_negative_validation(client: TestClient) -> None:
    resp = client.post(
        "/api/auth/register",
        json={
            "full_name": "A",
            "email": "not-an-email",
            "campus_id": "12",
            "password": "short",
            "role": "admin",
        },
    )
    assert resp.status_code == 422
