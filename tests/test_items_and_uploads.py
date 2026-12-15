"""Tests for lost/found item creation, multipart image uploads, search, and validation."""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from typing import Dict

from fastapi.testclient import TestClient


def test_create_lost_and_found_json_and_search(
    client: TestClient, student1_headers: Dict[str, str]
) -> None:
    today = date.today().isoformat()
    create_resp = client.post(
        "/api/items",
        headers=student1_headers,
        json={
            "report_type": "lost",
            "title": "Black Sony WH-1000XM5 Headphones",
            "description": "Left matte black Sony wireless headphones in hard gray carrying case.",
            "category": "electronics",
            "location": "Main Library - 3rd Floor",
            "date_occurred": today,
            "tags": "Sony, Headphones, Wireless, Case",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    assert created["status"] == "open"
    assert created["tags"] == "sony, headphones, wireless, case"

    search_resp = client.get("/api/items?report_type=lost&category=electronics&q=Sony")
    assert search_resp.status_code == 200
    titles = [row["title"] for row in search_resp.json()]
    assert "Black Sony WH-1000XM5 Headphones" in titles


def test_multipart_upload_computes_hash_and_serves_file(
    client: TestClient, student2_headers: Dict[str, str]
) -> None:
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    expected_hash = hashlib.sha256(png_bytes).hexdigest()
    today = date.today().isoformat()

    resp = client.post(
        "/api/items/upload",
        headers=student2_headers,
        data={
            "report_type": "found",
            "title": "Silver USB-C Flash Drive",
            "description": "Found a 128GB silver SanDisk USB-C drive near Lecture Hall B.",
            "category": "electronics",
            "location": "Lecture Hall B",
            "date_occurred": today,
            "tags": "usb, flash drive, sandisk",
        },
        files={"file": ("usb_drive.png", png_bytes, "image/png")},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["image_hash"] == expected_hash
    assert body["image_filename"] == "usb_drive.png"
    assert body["image_size_bytes"] == len(png_bytes)
    assert body["image_url"].startswith("/uploads/")

    file_resp = client.get(body["image_url"])
    assert file_resp.status_code == 200
    assert file_resp.content == png_bytes


def test_upload_and_item_negative_validation_cases(
    client: TestClient, student1_headers: Dict[str, str]
) -> None:
    # Unauthenticated creation -> 401
    unauth = client.post(
        "/api/items",
        json={
            "report_type": "lost",
            "title": "Unauthenticated Item",
            "description": "Should fail because no bearer token is attached.",
            "category": "other",
            "location": "Quad",
            "date_occurred": date.today().isoformat(),
        },
    )
    assert unauth.status_code == 401

    # Future date -> 422
    future_date = (date.today() + timedelta(days=5)).isoformat()
    future_resp = client.post(
        "/api/items",
        headers=student1_headers,
        json={
            "report_type": "lost",
            "title": "Future Wallet",
            "description": "Cannot lose an item five days in the future.",
            "category": "accessories",
            "location": "Quad",
            "date_occurred": future_date,
        },
    )
    assert future_resp.status_code == 422

    # Disallowed upload extension -> 422
    bad_upload = client.post(
        "/api/items/upload",
        headers=student1_headers,
        data={
            "report_type": "found",
            "title": "Suspicious Upload",
            "description": "Testing disallowed executable file extension rejection.",
            "category": "other",
            "location": "Campus Center",
            "date_occurred": date.today().isoformat(),
        },
        files={"file": ("malware.exe", b"MZ-fake-binary", "application/octet-stream")},
    )
    assert bad_upload.status_code == 422


def test_item_status_update_authorization(
    client: TestClient,
    student1_headers: Dict[str, str],
    student2_headers: Dict[str, str],
) -> None:
    create_resp = client.post(
        "/api/items",
        headers=student1_headers,
        json={
            "report_type": "lost",
            "title": "Green Canvas Tote Bag",
            "description": "Lost an olive green canvas tote bag with physics notes.",
            "category": "accessories",
            "location": "Physics Building",
            "date_occurred": date.today().isoformat(),
        },
    )
    item_id = create_resp.json()["id"]

    # Another student cannot close it -> 403
    forbidden = client.patch(
        f"/api/items/{item_id}/status",
        headers=student2_headers,
        json={"status": "closed"},
    )
    assert forbidden.status_code == 403

    # Owner can close and reopen it
    closed = client.patch(
        f"/api/items/{item_id}/status",
        headers=student1_headers,
        json={"status": "closed"},
    )
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
