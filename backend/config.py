"""Application configuration loaded from environment variables with safe defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass
class Settings:
    """Runtime settings for Smart Campus Lost & Found."""

    app_name: str = "Smart Campus Lost & Found"
    database_url: str = os.getenv(
        "DATABASE_URL",
        f"sqlite:///{(BASE_DIR / 'data' / 'campus_lost_found.db').as_posix()}",
    )
    upload_dir: Path = Path(
        os.getenv("UPLOAD_DIR", (BASE_DIR / "data" / "uploads").as_posix())
    )
    auth_secret: str = os.getenv(
        "AUTH_SECRET",
        "dev-only-change-me-in-production-campus-lost-found",
    )
    token_ttl_seconds: int = int(os.getenv("TOKEN_TTL_SECONDS", "86400"))
    pbkdf2_iterations: int = int(os.getenv("PBKDF2_ITERATIONS", "120000"))
    max_upload_bytes: int = int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))
    seed_on_startup: bool = os.getenv("SEED_ON_STARTUP", "true").lower() in {
        "1",
        "true",
        "yes",
    }
    match_notify_threshold: float = float(
        os.getenv("MATCH_NOTIFY_THRESHOLD", "0.35")
    )


def get_settings() -> Settings:
    """Return a fresh Settings snapshot reflecting current environment variables."""
    return Settings(
        database_url=os.getenv(
            "DATABASE_URL",
            f"sqlite:///{(BASE_DIR / 'data' / 'campus_lost_found.db').as_posix()}",
        ),
        upload_dir=Path(
            os.getenv("UPLOAD_DIR", (BASE_DIR / "data" / "uploads").as_posix())
        ),
        auth_secret=os.getenv(
            "AUTH_SECRET",
            "dev-only-change-me-in-production-campus-lost-found",
        ),
        token_ttl_seconds=int(os.getenv("TOKEN_TTL_SECONDS", "86400")),
        pbkdf2_iterations=int(os.getenv("PBKDF2_ITERATIONS", "120000")),
        max_upload_bytes=int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024))),
        seed_on_startup=os.getenv("SEED_ON_STARTUP", "true").lower()
        in {"1", "true", "yes"},
        match_notify_threshold=float(os.getenv("MATCH_NOTIFY_THRESHOLD", "0.35")),
    )
