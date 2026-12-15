"""FastAPI application entry point for Smart Campus Lost & Found."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from backend.config import BASE_DIR, get_settings
from backend.db import get_db, get_session_factory, init_db
from backend.models import Claim, Item, Notification, User, utc_now
from backend.schemas import (
    ALLOWED_CATEGORIES,
    ALLOWED_ITEM_STATUSES,
    ALLOWED_REPORT_TYPES,
    AuthTokenResponse,
    ClaimCreateRequest,
    ClaimResponse,
    ClaimVerifyRequest,
    GlobalMatchPairResponse,
    HealthResponse,
    ItemCreateRequest,
    ItemResponse,
    ItemStatusUpdateRequest,
    MatchBreakdown,
    MatchCandidateResponse,
    NotificationResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)
from backend.services.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    require_staff,
    verify_password,
)
from backend.services.matching import (
    MatchEvaluation,
    find_global_match_pairs,
    find_matches_for_item,
)
from backend.services.notifications import create_notification
from backend.services.seed import seed_if_empty
from backend.services.storage import save_item_upload

FRONTEND_DIR = BASE_DIR / "frontend"


def startup_initialize() -> None:
    """Initialize DB tables, upload directory, and idempotent seed data."""
    settings = get_settings()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    init_db(settings.database_url)
    if settings.seed_on_startup:
        session_factory = get_session_factory()
        with session_factory() as db:
            seed_if_empty(db)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Manage FastAPI startup initialization cleanly."""
    startup_initialize()
    yield


app = FastAPI(
    title="Smart Campus Lost & Found API",
    version="1.0.0",
    description=(
        "Full-stack lost and found platform with TF-IDF + Jaccard matching, "
        "multipart image upload hashing, staff claim verification, and notifications."
    ),
    lifespan=lifespan,
)


def _to_item_response(item: Item) -> ItemResponse:
    reporter_name = item.reporter.full_name if item.reporter else f"User #{item.reporter_id}"
    return ItemResponse(
        id=item.id,
        reporter_id=item.reporter_id,
        reporter_name=reporter_name,
        report_type=item.report_type,
        title=item.title,
        description=item.description,
        category=item.category,
        location=item.location,
        date_occurred=item.date_occurred,
        tags=item.tags,
        image_hash=item.image_hash,
        image_filename=item.image_filename,
        image_url=item.image_url,
        image_mime_type=item.image_mime_type,
        image_size_bytes=item.image_size_bytes,
        status=item.status,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _to_breakdown(evaluation: MatchEvaluation) -> MatchBreakdown:
    return MatchBreakdown(
        tfidf_score=evaluation.tfidf_score,
        jaccard_score=evaluation.jaccard_score,
        metadata_bonus=evaluation.metadata_bonus,
        image_hash_bonus=evaluation.image_hash_bonus,
        matched_tokens=evaluation.matched_tokens,
        reason=evaluation.reason,
    )


def _to_claim_response(claim: Claim) -> ClaimResponse:
    return ClaimResponse(
        id=claim.id,
        item_id=claim.item_id,
        item_title=claim.item.title if claim.item else f"Item #{claim.item_id}",
        item_report_type=claim.item.report_type if claim.item else "unknown",
        item_status=claim.item.status if claim.item else "unknown",
        matched_item_id=claim.matched_item_id,
        claimant_id=claim.claimant_id,
        claimant_name=claim.claimant.full_name if claim.claimant else f"User #{claim.claimant_id}",
        claimant_email=claim.claimant.email if claim.claimant else "",
        proof_details=claim.proof_details,
        contact_note=claim.contact_note,
        status=claim.status,
        reviewer_id=claim.reviewer_id,
        reviewer_name=claim.reviewer.full_name if claim.reviewer else None,
        review_notes=claim.review_notes,
        created_at=claim.created_at,
        reviewed_at=claim.reviewed_at,
    )


def _notify_matches_for_new_item(db: Session, new_item: Item) -> None:
    """Run matching engine for a newly created item and notify owners on high confidence."""
    threshold = get_settings().match_notify_threshold
    all_items = db.scalars(
        select(Item).options(joinedload(Item.reporter))
    ).all()
    matches = find_matches_for_item(
        new_item, all_items, min_score=threshold, limit=3
    )
    for candidate, evaluation in matches:
        create_notification(
            db,
            user_id=new_item.reporter_id,
            event_type="match_found",
            title=f"Match found ({evaluation.confidence_pct:.0f}%): {candidate.title}",
            message=(
                f"Your {new_item.report_type} item '{new_item.title}' may match "
                f"'{candidate.title}' ({evaluation.reason})."
            ),
            related_item_id=candidate.id,
        )
        if candidate.reporter_id != new_item.reporter_id:
            create_notification(
                db,
                user_id=candidate.reporter_id,
                event_type="match_found",
                title=f"New matching report ({evaluation.confidence_pct:.0f}%): {new_item.title}",
                message=(
                    f"A new {new_item.report_type} report '{new_item.title}' "
                    f"matches your item '{candidate.title}' ({evaluation.reason})."
                ),
                related_item_id=new_item.id,
            )


def _persist_new_item(
    db: Session,
    *,
    reporter: User,
    payload: ItemCreateRequest,
    image_filename: Optional[str] = None,
    image_url: Optional[str] = None,
    image_mime_type: Optional[str] = None,
    image_size_bytes: Optional[int] = None,
) -> Item:
    item = Item(
        reporter_id=reporter.id,
        report_type=payload.report_type,
        title=payload.title,
        description=payload.description,
        category=payload.category,
        location=payload.location,
        date_occurred=payload.date_occurred,
        tags=payload.tags,
        image_hash=payload.image_hash,
        image_filename=image_filename,
        image_url=image_url,
        image_mime_type=image_mime_type,
        image_size_bytes=image_size_bytes,
        status="open",
    )
    db.add(item)
    db.flush()
    _notify_matches_for_new_item(db, item)
    db.commit()
    db.refresh(item)
    return db.scalar(
        select(Item).options(joinedload(Item.reporter)).where(Item.id == item.id)
    ) or item


@app.get("/health", response_model=HealthResponse, tags=["System"])
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    """Return service health status and live summary counts."""
    items_count = db.scalar(select(func.count(Item.id))) or 0
    open_items_count = (
        db.scalar(select(func.count(Item.id)).where(Item.status == "open")) or 0
    )
    pending_claims_count = (
        db.scalar(select(func.count(Claim.id)).where(Claim.status == "pending")) or 0
    )
    return HealthResponse(
        status="ok",
        app_name=get_settings().app_name,
        items_count=items_count,
        open_items_count=open_items_count,
        pending_claims_count=pending_claims_count,
    )


@app.post(
    "/api/auth/register",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Authentication"],
)
def register_user(
    payload: UserRegisterRequest, db: Session = Depends(get_db)
) -> AuthTokenResponse:
    """Register a new student or staff account and return a signed bearer token."""
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this campus email already exists.",
        )

    user = User(
        full_name=payload.full_name,
        email=payload.email,
        campus_id=payload.campus_id,
        role=payload.role,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    settings = get_settings()
    token = create_access_token(user, ttl_seconds=settings.token_ttl_seconds)
    return AuthTokenResponse(
        access_token=token,
        expires_in=settings.token_ttl_seconds,
        user=UserResponse.model_validate(user),
    )


@app.post("/api/auth/login", response_model=AuthTokenResponse, tags=["Authentication"])
def login_user(
    payload: UserLoginRequest, db: Session = Depends(get_db)
) -> AuthTokenResponse:
    """Authenticate an existing campus user with PBKDF2 password verification."""
    user = db.scalar(select(User).where(User.email == payload.email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid campus email or password.",
        )

    settings = get_settings()
    token = create_access_token(user, ttl_seconds=settings.token_ttl_seconds)
    return AuthTokenResponse(
        access_token=token,
        expires_in=settings.token_ttl_seconds,
        user=UserResponse.model_validate(user),
    )


@app.get("/api/auth/me", response_model=UserResponse, tags=["Authentication"])
def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    """Return the authenticated user's profile."""
    return UserResponse.model_validate(current_user)


@app.post(
    "/api/items",
    response_model=ItemResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Items"],
)
def create_item_json(
    payload: ItemCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ItemResponse:
    """Create a lost or found item report from JSON metadata."""
    item = _persist_new_item(db, reporter=current_user, payload=payload)
    return _to_item_response(item)


@app.post(
    "/api/items/upload",
    response_model=ItemResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Items"],
)
async def create_item_multipart(
    report_type: str = Form(...),
    title: str = Form(...),
    description: str = Form(...),
    category: str = Form(...),
    location: str = Form(...),
    date_occurred: str = Form(...),
    tags: str = Form(""),
    image_hash: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ItemResponse:
    """Create a lost or found item report via multipart form with optional image upload."""
    try:
        validated = ItemCreateRequest(
            report_type=report_type,  # type: ignore[arg-type]
            title=title,
            description=description,
            category=category,  # type: ignore[arg-type]
            location=location,
            date_occurred=date_occurred,
            tags=tags,
            image_hash=image_hash,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.errors(),
        ) from exc

    upload_meta = None
    if file is not None and file.filename:
        upload_meta = await save_item_upload(file)
        validated.image_hash = upload_meta.image_hash

    item = _persist_new_item(
        db,
        reporter=current_user,
        payload=validated,
        image_filename=upload_meta.image_filename if upload_meta else None,
        image_url=upload_meta.image_url if upload_meta else None,
        image_mime_type=upload_meta.image_mime_type if upload_meta else None,
        image_size_bytes=upload_meta.image_size_bytes if upload_meta else None,
    )
    return _to_item_response(item)


@app.get("/api/items", response_model=List[ItemResponse], tags=["Items"])
def list_items(
    report_type: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    item_status: Optional[str] = Query(default=None, alias="status"),
    q: Optional[str] = Query(default=None, max_length=120),
    db: Session = Depends(get_db),
) -> List[ItemResponse]:
    """List and filter campus lost & found items by type, category, status, or keyword."""
    stmt = select(Item).options(joinedload(Item.reporter))

    if report_type:
        if report_type not in ALLOWED_REPORT_TYPES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid report_type '{report_type}'.",
            )
        stmt = stmt.where(Item.report_type == report_type)

    if category:
        if category not in ALLOWED_CATEGORIES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid category '{category}'.",
            )
        stmt = stmt.where(Item.category == category)

    if item_status:
        if item_status not in ALLOWED_ITEM_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid status '{item_status}'.",
            )
        stmt = stmt.where(Item.status == item_status)

    if q and q.strip():
        pattern = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Item.title).like(pattern),
                func.lower(Item.description).like(pattern),
                func.lower(Item.location).like(pattern),
                func.lower(Item.tags).like(pattern),
            )
        )

    stmt = stmt.order_by(Item.created_at.desc(), Item.id.desc())
    items = db.scalars(stmt).all()
    return [_to_item_response(item) for item in items]


@app.get("/api/items/{item_id}", response_model=ItemResponse, tags=["Items"])
def get_item(item_id: int, db: Session = Depends(get_db)) -> ItemResponse:
    """Fetch a single lost or found item report by ID."""
    item = db.scalar(
        select(Item).options(joinedload(Item.reporter)).where(Item.id == item_id)
    )
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item #{item_id} not found.",
        )
    return _to_item_response(item)


@app.patch("/api/items/{item_id}/status", response_model=ItemResponse, tags=["Items"])
def update_item_status(
    item_id: int,
    payload: ItemStatusUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ItemResponse:
    """Allow the item reporter or campus staff to close or reopen an item report."""
    item = db.scalar(
        select(Item).options(joinedload(Item.reporter)).where(Item.id == item_id)
    )
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item #{item_id} not found.",
        )
    if item.reporter_id != current_user.id and current_user.role != "staff":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the reporter or campus staff can update this item status.",
        )
    item.status = payload.status
    db.commit()
    db.refresh(item)
    return _to_item_response(item)


@app.get(
    "/api/items/{item_id}/matches",
    response_model=List[MatchCandidateResponse],
    tags=["Matching"],
)
def get_item_matches(
    item_id: int,
    min_score: float = Query(default=0.10, ge=0.0, le=1.0),
    limit: int = Query(default=10, ge=1, le=25),
    db: Session = Depends(get_db),
) -> List[MatchCandidateResponse]:
    """Compute ranked Lost <-> Found similarity candidates for a specific item."""
    source_item = db.scalar(
        select(Item).options(joinedload(Item.reporter)).where(Item.id == item_id)
    )
    if source_item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item #{item_id} not found.",
        )

    all_items = db.scalars(select(Item).options(joinedload(Item.reporter))).all()
    ranked = find_matches_for_item(
        source_item, all_items, min_score=min_score, limit=limit
    )
    return [
        MatchCandidateResponse(
            source_item_id=source_item.id,
            candidate_item=_to_item_response(candidate),
            similarity_score=evaluation.similarity_score,
            confidence_pct=evaluation.confidence_pct,
            breakdown=_to_breakdown(evaluation),
        )
        for candidate, evaluation in ranked
    ]


@app.get(
    "/api/matches/suggestions",
    response_model=List[GlobalMatchPairResponse],
    tags=["Matching"],
)
def get_global_match_suggestions(
    min_score: float = Query(default=0.20, ge=0.0, le=1.0),
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_db),
) -> List[GlobalMatchPairResponse]:
    """Return top open Lost <-> Found pairs across the campus database."""
    all_items = db.scalars(select(Item).options(joinedload(Item.reporter))).all()
    pairs = find_global_match_pairs(all_items, min_score=min_score, limit=limit)
    return [
        GlobalMatchPairResponse(
            lost_item=_to_item_response(lost_item),
            found_item=_to_item_response(found_item),
            similarity_score=evaluation.similarity_score,
            confidence_pct=evaluation.confidence_pct,
            breakdown=_to_breakdown(evaluation),
        )
        for lost_item, found_item, evaluation in pairs
    ]


@app.post(
    "/api/claims",
    response_model=ClaimResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Claims"],
)
def submit_claim(
    payload: ClaimCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClaimResponse:
    """Submit an ownership claim against an open item for staff verification."""
    item = db.scalar(
        select(Item).options(joinedload(Item.reporter)).where(Item.id == payload.item_id)
    )
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item #{payload.item_id} not found.",
        )
    if item.status != "open":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Item #{item.id} is '{item.status}' and cannot accept new claims.",
        )
    if item.reporter_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot submit a claim for an item you reported yourself.",
        )

    existing_pending = db.scalar(
        select(Claim).where(
            Claim.item_id == item.id,
            Claim.claimant_id == current_user.id,
            Claim.status == "pending",
        )
    )
    if existing_pending is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have a pending claim for this item.",
        )

    if payload.matched_item_id is not None:
        if payload.matched_item_id == item.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="matched_item_id must reference a different item.",
            )
        matched_item = db.get(Item, payload.matched_item_id)
        if matched_item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Matched item #{payload.matched_item_id} not found.",
            )
        if matched_item.report_type == item.report_type:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="matched_item_id must be the opposite report type (lost vs found).",
            )

    claim = Claim(
        item_id=item.id,
        matched_item_id=payload.matched_item_id,
        claimant_id=current_user.id,
        proof_details=payload.proof_details,
        contact_note=payload.contact_note,
        status="pending",
    )
    db.add(claim)
    db.flush()

    staff_users = db.scalars(select(User).where(User.role == "staff")).all()
    for staff_member in staff_users:
        create_notification(
            db,
            user_id=staff_member.id,
            event_type="claim_submitted",
            title=f"New claim awaiting verification: {item.title}",
            message=(
                f"{current_user.full_name} submitted a claim on {item.report_type} "
                f"item '{item.title}'."
            ),
            related_item_id=item.id,
            related_claim_id=claim.id,
        )

    if item.reporter_id != current_user.id:
        create_notification(
            db,
            user_id=item.reporter_id,
            event_type="claim_submitted",
            title=f"Claim submitted on your report: {item.title}",
            message=(
                f"A user submitted a claim for '{item.title}'. "
                f"Campus staff will review ownership proof."
            ),
            related_item_id=item.id,
            related_claim_id=claim.id,
        )

    db.commit()
    loaded = db.scalar(
        select(Claim)
        .options(
            joinedload(Claim.item),
            joinedload(Claim.claimant),
            joinedload(Claim.reviewer),
        )
        .where(Claim.id == claim.id)
    )
    assert loaded is not None
    return _to_claim_response(loaded)


@app.get("/api/claims", response_model=List[ClaimResponse], tags=["Claims"])
def list_claims(
    claim_status: Optional[str] = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[ClaimResponse]:
    """List claims: staff sees all claims; students see claims they filed or own."""
    if claim_status and claim_status not in {"pending", "approved", "rejected"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid claim status '{claim_status}'.",
        )

    stmt = (
        select(Claim)
        .join(Claim.item)
        .options(
            joinedload(Claim.item),
            joinedload(Claim.claimant),
            joinedload(Claim.reviewer),
        )
    )
    if current_user.role != "staff":
        stmt = stmt.where(
            or_(
                Claim.claimant_id == current_user.id,
                Item.reporter_id == current_user.id,
            )
        )
    if claim_status:
        stmt = stmt.where(Claim.status == claim_status)

    stmt = stmt.order_by(Claim.created_at.desc(), Claim.id.desc())
    claims = db.scalars(stmt).all()
    return [_to_claim_response(c) for c in claims]


@app.post(
    "/api/claims/{claim_id}/verify",
    response_model=ClaimResponse,
    tags=["Claims"],
)
def verify_claim(
    claim_id: int,
    payload: ClaimVerifyRequest,
    staff_user: User = Depends(require_staff),
    db: Session = Depends(get_db),
) -> ClaimResponse:
    """Approve or reject a pending claim (staff only) and notify stakeholders."""
    claim = db.scalar(
        select(Claim)
        .options(
            joinedload(Claim.item),
            joinedload(Claim.matched_item),
            joinedload(Claim.claimant),
            joinedload(Claim.reviewer),
        )
        .where(Claim.id == claim_id)
    )
    if claim is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Claim #{claim_id} not found.",
        )
    if claim.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Claim #{claim.id} has already been {claim.status}.",
        )

    claim.status = payload.decision
    claim.reviewer_id = staff_user.id
    claim.review_notes = payload.review_notes or (
        "Ownership verified by campus staff."
        if payload.decision == "approved"
        else "Ownership proof could not be verified."
    )
    claim.reviewed_at = utc_now()

    if payload.decision == "approved":
        claim.item.status = "claimed"
        if claim.matched_item is not None and claim.matched_item.status == "open":
            claim.matched_item.status = "resolved"

        # Supersede other pending claims on the same item
        other_pending = db.scalars(
            select(Claim).where(
                Claim.item_id == claim.item_id,
                Claim.id != claim.id,
                Claim.status == "pending",
            )
        ).all()
        for other in other_pending:
            other.status = "rejected"
            other.reviewer_id = staff_user.id
            other.review_notes = "Superseded by another approved ownership claim."
            other.reviewed_at = claim.reviewed_at
            create_notification(
                db,
                user_id=other.claimant_id,
                event_type="claim_rejected",
                title=f"Claim closed: {claim.item.title}",
                message=(
                    f"Another ownership claim for '{claim.item.title}' was approved "
                    f"by campus staff."
                ),
                related_item_id=claim.item_id,
                related_claim_id=other.id,
            )

        create_notification(
            db,
            user_id=claim.claimant_id,
            event_type="claim_approved",
            title=f"Claim approved: {claim.item.title}",
            message=(
                f"Staff verified your claim for '{claim.item.title}'. "
                f"Notes: {claim.review_notes}"
            ),
            related_item_id=claim.item_id,
            related_claim_id=claim.id,
        )
        if claim.item.reporter_id != claim.claimant_id:
            create_notification(
                db,
                user_id=claim.item.reporter_id,
                event_type="claim_approved",
                title=f"Item claimed & resolved: {claim.item.title}",
                message=(
                    f"A claim for '{claim.item.title}' was approved by "
                    f"{staff_user.full_name}."
                ),
                related_item_id=claim.item_id,
                related_claim_id=claim.id,
            )
    else:
        create_notification(
            db,
            user_id=claim.claimant_id,
            event_type="claim_rejected",
            title=f"Claim rejected: {claim.item.title}",
            message=(
                f"Your claim for '{claim.item.title}' was rejected. "
                f"Notes: {claim.review_notes}"
            ),
            related_item_id=claim.item_id,
            related_claim_id=claim.id,
        )

    db.commit()
    db.expire_all()
    reloaded = db.scalar(
        select(Claim)
        .options(
            joinedload(Claim.item),
            joinedload(Claim.claimant),
            joinedload(Claim.reviewer),
        )
        .where(Claim.id == claim.id)
    )
    assert reloaded is not None
    return _to_claim_response(reloaded)


@app.get(
    "/api/notifications",
    response_model=List[NotificationResponse],
    tags=["Notifications"],
)
def list_notifications(
    unread_only: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[NotificationResponse]:
    """Return notifications for the currently authenticated user."""
    stmt = select(Notification).where(Notification.user_id == current_user.id)
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    stmt = stmt.order_by(Notification.created_at.desc(), Notification.id.desc())
    rows = db.scalars(stmt).all()
    return [NotificationResponse.model_validate(row) for row in rows]


@app.patch(
    "/api/notifications/{notification_id}/read",
    response_model=NotificationResponse,
    tags=["Notifications"],
)
def mark_notification_read(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationResponse:
    """Mark a single notification as read by its owner."""
    notif = db.get(Notification, notification_id)
    if notif is None or notif.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Notification #{notification_id} not found.",
        )
    notif.is_read = True
    db.commit()
    db.refresh(notif)
    return NotificationResponse.model_validate(notif)


@app.post("/api/notifications/read-all", tags=["Notifications"])
def mark_all_notifications_read(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Mark all notifications belonging to the current user as read."""
    rows = db.scalars(
        select(Notification).where(
            Notification.user_id == current_user.id,
            Notification.is_read.is_(False),
        )
    ).all()
    for row in rows:
        row.is_read = True
    db.commit()
    return {"marked_read": len(rows)}


@app.get("/uploads/{filename}", tags=["Uploads"])
def serve_uploaded_file(filename: str) -> FileResponse:
    """Serve stored item upload safely from the configured upload directory."""
    safe_name = Path(filename).name
    if safe_name != filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid filename.",
        )
    target = get_settings().upload_dir / safe_name
    if not target.exists() or not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Uploaded file not found.",
        )
    return FileResponse(target)


@app.get("/", include_in_schema=False)
def serve_frontend_index() -> FileResponse:
    """Serve the interactive web dashboard at the root path."""
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Frontend index.html not found.",
        )
    return FileResponse(index_path)


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")
