"""Shared pytest fixtures for backend unit, integration, API, and failure tests."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.session import get_db
from app.main import create_app


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    """Return test settings backed by invoice_intel_test."""
    return get_settings()


@pytest.fixture(scope="session")
def test_engine(test_settings: Settings) -> Generator[Engine, None, None]:
    """Run Alembic migrations once against invoice_intel_test."""
    engine = create_engine(test_settings.test_database_url, pool_pre_ping=True, future=True)
    alembic_cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", test_settings.test_database_url)
    command.upgrade(alembic_cfg, "head")
    yield engine
    engine.dispose()


@pytest.fixture()
def db_session(test_engine: Engine) -> Generator[Session, None, None]:
    """Provide a clean test database session, truncating all tables after each test."""
    testing_session_local = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    session = testing_session_local()
    try:
        yield session
    finally:
        session.close()
        with test_engine.begin() as conn:
            conn.execute(
                text(
                    "TRUNCATE TABLE corrections, validation_issues, line_items, "
                    "extractions, document_pages, processing_events, processing_jobs, "
                    "chunks, documents RESTART IDENTITY CASCADE"
                )
            )


@pytest.fixture()
def client(
    test_engine: Engine,
    db_session: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[TestClient, None, None]:
    """FastAPI TestClient wired to the test database and temporary storage."""
    storage_dir = tmp_path / "storage"
    chroma_dir = tmp_path / "chroma"
    storage_dir.mkdir(parents=True, exist_ok=True)
    chroma_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("STORAGE_DIR", str(storage_dir))
    monkeypatch.setenv("CHROMA_PERSIST_DIR", str(chroma_dir))
    monkeypatch.setenv("EMBEDDER_PROVIDER", "hash")
    monkeypatch.setattr("app.services.document_service.enqueue_document_task", lambda _doc_id: None)
    get_settings.cache_clear()

    request_session_local = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        req_db = request_session_local()
        try:
            yield req_db
        finally:
            req_db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    get_settings.cache_clear()
