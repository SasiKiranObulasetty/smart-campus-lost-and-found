"""Multipart upload validation, SHA-256 content hashing, and local file storage."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, UploadFile, status

from backend.config import get_settings

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
ALLOWED_CONTENT_TYPES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
    "application/octet-stream",
}


@dataclass
class StoredUploadMetadata:
    """Metadata produced after validating and persisting an uploaded item image."""

    image_hash: str
    image_filename: str
    image_url: str
    image_mime_type: str
    image_size_bytes: int


async def save_item_upload(upload: UploadFile) -> StoredUploadMetadata:
    """Validate, hash, and persist a multipart image upload to UPLOAD_DIR."""
    settings = get_settings()
    original_name = Path(upload.filename or "upload.bin").name
    suffix = Path(original_name).suffix.lower()

    if suffix not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Unsupported file extension '{suffix or 'none'}'. "
                f"Allowed: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}."
            ),
        )

    content_type = (upload.content_type or "application/octet-stream").lower()
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported upload content type '{content_type}'.",
        )

    raw_bytes = await upload.read()
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Uploaded file cannot be empty.",
        )
    if len(raw_bytes) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=(
                f"Uploaded file exceeds maximum allowed size of "
                f"{settings.max_upload_bytes} bytes."
            ),
        )

    content_hash = hashlib.sha256(raw_bytes).hexdigest()
    safe_filename = f"{content_hash[:16]}_{secrets.token_hex(4)}{suffix}"
    upload_dir = settings.upload_dir
    upload_dir.mkdir(parents=True, exist_ok=True)
    destination = upload_dir / safe_filename
    destination.write_bytes(raw_bytes)

    return StoredUploadMetadata(
        image_hash=content_hash,
        image_filename=original_name,
        image_url=f"/uploads/{safe_filename}",
        image_mime_type=content_type,
        image_size_bytes=len(raw_bytes),
    )
