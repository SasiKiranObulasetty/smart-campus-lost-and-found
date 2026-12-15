"""Tests for claim submission, staff verification RBAC, state transitions, and notifications."""

from __future__ import annotations

from datetime import date
from typing import Dict

from fastapi.testclient import TestClient


def _create_pair(
    client: TestClient,
    student1_headers: Dict[str, str],
    student2_headers: Dict[str, str],
):
    today = date.today().isoformat()
    lost = client.post(
        "/api/items",
        headers=student1_headers,
        json={
            "report_type": "lost",
            "title": "Silver AirPods Pro Case",
            "description": "Lost AirPods Pro charging case engraved with initials AP.",
            "category": "electronics",
            "location": "Gymnasium Locker Hall",
            "date_occurred": today,
            "tags": "airpods, pro, engraved, gym",
        },
    ).json()

    found = client.post(
        "/api/items",
        headers=student2_headers,
        json={
            "report_type": "found",
            "title": "Apple AirPods Pro Charging Case",
            "description": "Found AirPods Pro case with AP engraving outside Gymnasium locker room.",
            "category": "electronics",
            "location": "Gymnasium Locker Hall",
            "date_occurred": today,
            "tags": "airpods, case, gym",
        },
    ).json()
    return lost, found


def test_unauthorized_claim_verification_forbidden(
    client: TestClient,
    student1_headers: Dict[str, str],
    student2_headers: Dict[str, str],
) -> None:
    lost, found = _create_pair(client, student1_headers, student2_headers)

    claim_resp = client.post(
        "/api/claims",
        headers=student1_headers,
        json={
            "item_id": found["id"],
            "matched_item_id": lost["id"],
            "proof_details": "Case has engraved initials AP and Bluetooth name Aarav-AirPods.",
            "contact_note": "Can verify pairing in person.",
        },
    )
    assert claim_resp.status_code == 201
    claim_id = claim_resp.json()["id"]

    # Student role cannot verify claims -> 403 Forbidden
    student_verify = client.post(
        f"/api/claims/{claim_id}/verify",
        headers=student2_headers,
        json={"decision": "approved", "review_notes": "Self-approving"},
    )
    assert student_verify.status_code == 403


def test_claim_approval_updates_items_and_notifies(
    client: TestClient,
    student1_headers: Dict[str, str],
    student2_headers: Dict[str, str],
    staff_headers: Dict[str, str],
) -> None:
    lost, found = _create_pair(client, student1_headers, student2_headers)

    claim_resp = client.post(
        "/api/claims",
        headers=student1_headers,
        json={
            "item_id": found["id"],
            "matched_item_id": lost["id"],
            "proof_details": "Engraved initials AP on rear hinge and serial ends in 7K9Q.",
            "contact_note": "Meet at Student Services Desk.",
        },
    )
    assert claim_resp.status_code == 201
    claim_id = claim_resp.json()["id"]

    # Staff approves claim
    verify_resp = client.post(
        f"/api/claims/{claim_id}/verify",
        headers=staff_headers,
        json={"decision": "approved", "review_notes": "Bluetooth pairing verified at desk."},
    )
    assert verify_resp.status_code == 200
    verified = verify_resp.json()
    assert verified["status"] == "approved"
    assert verified["reviewer_name"] == "Jordan Brooks"

    # Found item becomes claimed; linked lost item becomes resolved
    found_after = client.get(f"/api/items/{found['id']}").json()
    lost_after = client.get(f"/api/items/{lost['id']}").json()
    assert found_after["status"] == "claimed"
    assert lost_after["status"] == "resolved"

    # Claimant receives approval notification and can mark read
    notifs_resp = client.get("/api/notifications", headers=student1_headers)
    assert notifs_resp.status_code == 200
    notifs = notifs_resp.json()
    approval_notif = next(
        n for n in notifs if n["event_type"] == "claim_approved" and n["related_claim_id"] == claim_id
    )
    assert approval_notif["is_read"] is False

    mark_resp = client.patch(
        f"/api/notifications/{approval_notif['id']}/read",
        headers=student1_headers,
    )
    assert mark_resp.status_code == 200
    assert mark_resp.json()["is_read"] is True


def test_claim_rejection_and_reverification_conflict(
    client: TestClient,
    student1_headers: Dict[str, str],
    student2_headers: Dict[str, str],
    staff_headers: Dict[str, str],
) -> None:
    _, found = _create_pair(client, student1_headers, student2_headers)

    claim_resp = client.post(
        "/api/claims",
        headers=student1_headers,
        json={
            "item_id": found["id"],
            "proof_details": "I think these might be mine from yesterday.",
        },
    )
    claim_id = claim_resp.json()["id"]

    reject_resp = client.post(
        f"/api/claims/{claim_id}/verify",
        headers=staff_headers,
        json={"decision": "rejected", "review_notes": "Proof did not match engraving."},
    )
    assert reject_resp.status_code == 200
    assert reject_resp.json()["status"] == "rejected"

    # Item remains open after rejection
    assert client.get(f"/api/items/{found['id']}").json()["status"] == "open"

    # Cannot re-verify an already rejected claim -> 409 Conflict
    second_verify = client.post(
        f"/api/claims/{claim_id}/verify",
        headers=staff_headers,
        json={"decision": "approved", "review_notes": "Changed mind"},
    )
    assert second_verify.status_code == 409


def test_claim_negative_validation_cases(
    client: TestClient,
    student1_headers: Dict[str, str],
    student2_headers: Dict[str, str],
    staff_headers: Dict[str, str],
) -> None:
    lost, found = _create_pair(client, student1_headers, student2_headers)

    # Cannot claim own item -> 400
    own_claim = client.post(
        "/api/claims",
        headers=student2_headers,
        json={
            "item_id": found["id"],
            "proof_details": "Trying to claim my own found report.",
        },
    )
    assert own_claim.status_code == 400

    # Proof too short -> 422
    short_proof = client.post(
        "/api/claims",
        headers=student1_headers,
        json={"item_id": found["id"], "proof_details": "Mine"},
    )
    assert short_proof.status_code == 422

    # Valid claim, then duplicate pending claim -> 409
    first = client.post(
        "/api/claims",
        headers=student1_headers,
        json={
            "item_id": found["id"],
            "matched_item_id": lost["id"],
            "proof_details": "Engraved AP initials and matching serial.",
        },
    )
    assert first.status_code == 201

    duplicate = client.post(
        "/api/claims",
        headers=student1_headers,
        json={
            "item_id": found["id"],
            "proof_details": "Submitting duplicate pending claim.",
        },
    )
    assert duplicate.status_code == 409

    # Approve it so item is claimed, then another user trying to claim gets 400
    client.post(
        f"/api/claims/{first.json()['id']}/verify",
        headers=staff_headers,
        json={"decision": "approved", "review_notes": "Verified."},
    )
    after_claimed = client.post(
        "/api/claims",
        headers=staff_headers,
        json={
            "item_id": found["id"],
            "proof_details": "Trying to claim an already claimed item.",
        },
    )
    assert after_claimed.status_code == 400
