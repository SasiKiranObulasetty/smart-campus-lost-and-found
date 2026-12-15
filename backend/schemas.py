"""Pydantic schemas for request validation and API responses."""

from __future__ import annotations

from datetime import date, datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

ALLOWED_ROLES = ("student", "staff")
ALLOWED_REPORT_TYPES = ("lost", "found")
ALLOWED_CATEGORIES = (
    "id_card",
    "electronics",
    "books",
    "keys",
    "accessories",
    "clothing",
    "other",
)
ALLOWED_ITEM_STATUSES = ("open", "claimed", "resolved", "closed")
ALLOWED_CLAIM_DECISIONS = ("approved", "rejected")


class UserRegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=180)
    campus_id: str = Field(..., min_length=3, max_length=40)
    password: str = Field(..., min_length=8, max_length=128)
    role: Literal["student", "staff"] = "student"

    @field_validator("full_name", "campus_id")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank.")
        return cleaned

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Valid campus email address is required.")
        return cleaned


class UserLoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=180)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: str
    campus_id: str
    role: str
    created_at: datetime


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


class ItemCreateRequest(BaseModel):
    report_type: Literal["lost", "found"]
    title: str = Field(..., min_length=3, max_length=160)
    description: str = Field(..., min_length=8, max_length=2000)
    category: Literal[
        "id_card",
        "electronics",
        "books",
        "keys",
        "accessories",
        "clothing",
        "other",
    ]
    location: str = Field(..., min_length=2, max_length=120)
    date_occurred: str = Field(..., min_length=10, max_length=10)
    tags: str = Field(default="", max_length=300)
    image_hash: Optional[str] = Field(default=None, max_length=64)

    @field_validator("title", "description", "location")
    @classmethod
    def validate_trimmed_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be whitespace only.")
        return cleaned

    @field_validator("date_occurred")
    @classmethod
    def validate_iso_date(cls, value: str) -> str:
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("date_occurred must be YYYY-MM-DD.") from exc
        if parsed > date.today():
            raise ValueError("date_occurred cannot be in the future.")
        return value

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, value: str) -> str:
        parts = [part.strip().lower() for part in value.split(",") if part.strip()]
        return ", ".join(dict.fromkeys(parts))

    @field_validator("image_hash")
    @classmethod
    def normalize_image_hash(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip().lower()
        return cleaned or None


class ItemStatusUpdateRequest(BaseModel):
    status: Literal["open", "closed"]


class ItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    reporter_id: int
    reporter_name: str
    report_type: str
    title: str
    description: str
    category: str
    location: str
    date_occurred: str
    tags: str
    image_hash: Optional[str] = None
    image_filename: Optional[str] = None
    image_url: Optional[str] = None
    image_mime_type: Optional[str] = None
    image_size_bytes: Optional[int] = None
    status: str
    created_at: datetime
    updated_at: datetime


class MatchBreakdown(BaseModel):
    tfidf_score: float
    jaccard_score: float
    metadata_bonus: float
    image_hash_bonus: float
    matched_tokens: List[str]
    reason: str


class MatchCandidateResponse(BaseModel):
    source_item_id: int
    candidate_item: ItemResponse
    similarity_score: float
    confidence_pct: float
    breakdown: MatchBreakdown


class GlobalMatchPairResponse(BaseModel):
    lost_item: ItemResponse
    found_item: ItemResponse
    similarity_score: float
    confidence_pct: float
    breakdown: MatchBreakdown


class ClaimCreateRequest(BaseModel):
    item_id: int = Field(..., ge=1)
    matched_item_id: Optional[int] = Field(default=None, ge=1)
    proof_details: str = Field(..., min_length=10, max_length=1500)
    contact_note: str = Field(default="", max_length=200)

    @field_validator("proof_details")
    @classmethod
    def validate_proof(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("Please provide at least 10 characters of ownership proof.")
        return cleaned

    @field_validator("contact_note")
    @classmethod
    def clean_contact_note(cls, value: str) -> str:
        return value.strip()


class ClaimVerifyRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    review_notes: str = Field(default="", max_length=1000)

    @field_validator("review_notes")
    @classmethod
    def clean_review_notes(cls, value: str) -> str:
        return value.strip()


class ClaimResponse(BaseModel):
    id: int
    item_id: int
    item_title: str
    item_report_type: str
    item_status: str
    matched_item_id: Optional[int] = None
    claimant_id: int
    claimant_name: str
    claimant_email: str
    proof_details: str
    contact_note: str
    status: str
    reviewer_id: Optional[int] = None
    reviewer_name: Optional[str] = None
    review_notes: Optional[str] = None
    created_at: datetime
    reviewed_at: Optional[datetime] = None


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    event_type: str
    title: str
    message: str
    related_item_id: Optional[int] = None
    related_claim_id: Optional[int] = None
    is_read: bool
    created_at: datetime


class HealthResponse(BaseModel):
    status: str
    app_name: str
    items_count: int
    open_items_count: int
    pending_claims_count: int
