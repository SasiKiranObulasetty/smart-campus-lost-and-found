"""Idempotent database seeding for initial campus demo items, users, and notifications."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import BASE_DIR
from backend.models import Claim, Item, User
from backend.services.auth import hash_password
from backend.services.matching import find_matches_for_item
from backend.services.notifications import create_notification

SEED_FILE = BASE_DIR / "data" / "seed_data.json"


def seed_if_empty(db: Session, seed_path: Path | None = None) -> bool:
    """Populate realistic demo users, items, a pending claim, and notifications if empty.

    Returns True if seed data was inserted, False if data already existed.
    """
    existing_users = db.scalar(select(func.count(User.id))) or 0
    existing_items = db.scalar(select(func.count(Item.id))) or 0
    if existing_users > 0 or existing_items > 0:
        return False

    target_path = seed_path or SEED_FILE
    if not target_path.exists():
        return False

    payload = json.loads(target_path.read_text(encoding="utf-8"))
    users_by_email: Dict[str, User] = {}

    for entry in payload.get("users", []):
        user = User(
            full_name=entry["full_name"],
            email=entry["email"].strip().lower(),
            campus_id=entry["campus_id"],
            role=entry.get("role", "student"),
            password_hash=hash_password(entry["password"]),
        )
        db.add(user)
        users_by_email[user.email] = user

    db.flush()

    today = date.today()
    created_items = []
    for entry in payload.get("items", []):
        reporter = users_by_email.get(entry["reporter_email"].strip().lower())
        if reporter is None:
            continue
        days_ago = int(entry.get("days_ago", 0))
        occurred = (today - timedelta(days=max(0, days_ago))).isoformat()
        item = Item(
            reporter_id=reporter.id,
            report_type=entry["report_type"],
            title=entry["title"],
            description=entry["description"],
            category=entry["category"],
            location=entry["location"],
            date_occurred=occurred,
            tags=entry.get("tags", ""),
            image_hash=entry.get("image_hash"),
            status="open",
        )
        db.add(item)
        created_items.append(item)

    db.flush()

    # Generate initial high-confidence match notifications for seeded items
    for item in created_items:
        matches = find_matches_for_item(item, created_items, min_score=0.45, limit=1)
        if matches:
            candidate, evaluation = matches[0]
            create_notification(
                db,
                user_id=item.reporter_id,
                event_type="match_found",
                title=f"Potential match ({evaluation.confidence_pct:.0f}%): {candidate.title}",
                message=(
                    f"Your {item.report_type} report '{item.title}' matched "
                    f"'{candidate.title}' ({evaluation.reason})."
                ),
                related_item_id=candidate.id,
            )

    # Seed one pending claim so the Staff Verification Queue is immediately demonstrable
    student1 = users_by_email.get("student1@campus.edu")
    found_id_card = next(
        (
            it
            for it in created_items
            if it.report_type == "found" and it.category == "id_card"
        ),
        None,
    )
    lost_id_card = next(
        (
            it
            for it in created_items
            if it.report_type == "lost" and it.category == "id_card"
        ),
        None,
    )
    staff_user = users_by_email.get("staff@campus.edu")

    if student1 is not None and found_id_card is not None:
        claim = Claim(
            item_id=found_id_card.id,
            matched_item_id=lost_id_card.id if lost_id_card else None,
            claimant_id=student1.id,
            proof_details=(
                "Campus ID ends in 1041, has a small scuff on the lower-left "
                "barcode corner and a navy engineering department lanyard."
            ),
            contact_note="Available at Science Library desk after 2:00 PM.",
            status="pending",
        )
        db.add(claim)
        db.flush()

        if staff_user is not None:
            create_notification(
                db,
                user_id=staff_user.id,
                event_type="claim_submitted",
                title=f"Pending claim verification: {found_id_card.title}",
                message=(
                    f"{student1.full_name} submitted a claim for "
                    f"'{found_id_card.title}' awaiting staff review."
                ),
                related_item_id=found_id_card.id,
                related_claim_id=claim.id,
            )

    db.commit()
    return True
