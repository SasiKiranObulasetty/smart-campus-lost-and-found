"""Database engine, session management, and schema initialization."""

from __future__ import annotations

from pathlib import Path
from typing import Generator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.config import get_settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None
_configured_url: str | None = None


def _build_engine(database_url: str) -> Engine:
    if database_url.startswith("sqlite:///"):
        db_file = database_url.replace("sqlite:///", "", 1)
        if db_file and db_file != ":memory:":
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)
        return create_engine(
            database_url,
            connect_args={"check_same_thread": False},
            future=True,
        )
    return create_engine(database_url, future=True)


def configure_database(database_url: str | None = None) -> Engine:
    """Configure or reconfigure the global SQLAlchemy engine and sessionmaker."""
    global _engine, _SessionLocal, _configured_url
    target_url = database_url or get_settings().database_url
    if _engine is not None and _configured_url == target_url:
        return _engine
    if _engine is not None:
        _engine.dispose()
    _engine = _build_engine(target_url)
    _SessionLocal = sessionmaker(
        bind=_engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
        class_=Session,
    )
    _configured_url = target_url
    return _engine


def get_engine() -> Engine:
    """Return the active SQLAlchemy engine, initializing it if needed."""
    current_url = get_settings().database_url
    if _engine is None or _configured_url != current_url:
        return configure_database(current_url)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the active sessionmaker."""
    get_engine()
    assert _SessionLocal is not None
    return _SessionLocal


def init_db(database_url: str | None = None) -> None:
    """Create all database tables if they do not exist."""
    import backend.models  # noqa: F401  Ensure ORM models are registered

    engine = configure_database(database_url)
    Base.metadata.create_all(bind=engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session per request."""
    session_factory = get_session_factory()
    db = session_factory()
    try:
        yield db
    finally:
        db.close()
