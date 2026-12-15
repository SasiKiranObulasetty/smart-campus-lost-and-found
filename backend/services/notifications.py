"""Notification creation helpers for match discovery and claim lifecycle updates."""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.models import Notification


def create_notification(
    db: Session,
    *,
    user_id: int,
    event_type: str,
    title: str,
    message: str,
    related_item_id: int | None = None,
    related_claim_id: int | None = None,
) -> Notification:
    """Add an unread notification row to the current database session."""
    notification = Notification(
        user_id=user_id,
        event_type=event_type,
        title=title,
        message=message,
        related_item_id=related_item_id,
        related_claim_id=related_claim_id,
        is_read=False,
    )
    db.add(notification)
    return notification
