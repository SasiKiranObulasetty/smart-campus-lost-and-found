"""Tests for TF-IDF + Jaccard + metadata + image hash matching engine."""

from __future__ import annotations

from datetime import date
from typing import Dict

from fastapi.testclient import TestClient


def test_matching_ranks_true_pair_above_unrelated(
    client: TestClient,
    student1_headers: Dict[str, str],
    student2_headers: Dict[str, str],
) -> None:
    today = date.today().isoformat()

    lost_calc = client.post(
        "/api/items",
        headers=student1_headers,
        json={
            "report_type": "lost",
            "title": "Texas Instruments TI-84 Plus CE Graphing Calculator",
            "description": "Lost my blue TI-84 Plus CE graphing calculator with a small scratch on the slide cover in Math Building 201.",
            "category": "electronics",
            "location": "Math Building - Room 201",
            "date_occurred": today,
            "tags": "ti-84, graphing calculator, blue, math building",
        },
    ).json()

    found_calc = client.post(
        "/api/items",
        headers=student2_headers,
        json={
            "report_type": "found",
            "title": "Blue TI-84 Plus CE Calculator Found in Math 201",
            "description": "Picked up a blue Texas Instruments TI-84 Plus CE graphing calculator with scratched slide cover at Math Building 201.",
            "category": "electronics",
            "location": "Math Building - Room 201",
            "date_occurred": today,
            "tags": "calculator, ti-84, blue, math",
        },
    ).json()

    found_umbrella = client.post(
        "/api/items",
        headers=student2_headers,
        json={
            "report_type": "found",
            "title": "Red Compact Folding Umbrella",
            "description": "Found a red folding rain umbrella near the Campus Bookstore entrance.",
            "category": "accessories",
            "location": "Campus Bookstore",
            "date_occurred": today,
            "tags": "umbrella, red, rain",
        },
    ).json()

    match_resp = client.get(f"/api/items/{lost_calc['id']}/matches?min_score=0.0")
    assert match_resp.status_code == 200
    candidates = match_resp.json()
    assert len(candidates) >= 2

    top_match = candidates[0]
    assert top_match["candidate_item"]["id"] == found_calc["id"]
    assert top_match["confidence_pct"] >= 65.0
    assert top_match["breakdown"]["tfidf_score"] > 0.3
    assert top_match["breakdown"]["jaccard_score"] > 0.3
    assert "ti" in top_match["breakdown"]["matched_tokens"] or "84" in top_match["breakdown"]["matched_tokens"]

    umbrella_match = next(
        c for c in candidates if c["candidate_item"]["id"] == found_umbrella["id"]
    )
    assert top_match["similarity_score"] > umbrella_match["similarity_score"] + 0.40


def test_image_hash_boosts_match_confidence(
    client: TestClient,
    student1_headers: Dict[str, str],
    student2_headers: Dict[str, str],
) -> None:
    today = date.today().isoformat()
    sample_png = b"\x89PNG\r\n\x1a\nIDENTICAL_PHOTO_BYTES_FOR_MATCH_TEST"

    lost_item = client.post(
        "/api/items/upload",
        headers=student1_headers,
        data={
            "report_type": "lost",
            "title": "White Ceramic Travel Mug",
            "description": "Lost white ceramic mug with bamboo lid near Humanities Courtyard.",
            "category": "other",
            "location": "Humanities Courtyard",
            "date_occurred": today,
            "tags": "mug, ceramic, white",
        },
        files={"file": ("mug_lost.png", sample_png, "image/png")},
    ).json()

    found_same_img = client.post(
        "/api/items/upload",
        headers=student2_headers,
        data={
            "report_type": "found",
            "title": "White Ceramic Mug with Bamboo Lid",
            "description": "Found white ceramic travel mug at Humanities Courtyard bench.",
            "category": "other",
            "location": "Humanities Courtyard",
            "date_occurred": today,
            "tags": "mug, ceramic, bamboo",
        },
        files={"file": ("mug_found.png", sample_png, "image/png")},
    ).json()

    resp = client.get(f"/api/items/{lost_item['id']}/matches?min_score=0.2")
    assert resp.status_code == 200
    matches = resp.json()
    target = next(m for m in matches if m["candidate_item"]["id"] == found_same_img["id"])
    assert target["breakdown"]["image_hash_bonus"] == 0.3
    assert target["confidence_pct"] >= 80.0


def test_global_match_suggestions_endpoint(client: TestClient) -> None:
    resp = client.get("/api/matches/suggestions?min_score=0.3")
    assert resp.status_code == 200
    pairs = resp.json()
    assert len(pairs) >= 2
    for pair in pairs:
        assert pair["lost_item"]["report_type"] == "lost"
        assert pair["found_item"]["report_type"] == "found"
        assert pair["confidence_pct"] >= 30.0
