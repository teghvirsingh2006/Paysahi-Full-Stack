"""Shared, isolated fixtures for authentication tests."""

import os
import secrets
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

# These values must be set before any application import. The application
# creates its SQLAlchemy engine while importing app.database.connection.
TEST_DATABASE_URL = "sqlite+pysqlite:///:memory:"
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["JWT_SECRET_KEY"] = secrets.token_urlsafe(32)

# Pydantic Settings is configured to load ``.env`` relative to the current
# directory. Import the app from a fresh empty temporary directory so tests
# never open the project's .env file. Restore the caller's directory directly
# after the one-time application imports.
_backend_directory = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_backend_directory))
_original_cwd = Path.cwd()
with tempfile.TemporaryDirectory(prefix="paysahi-auth-settings-") as _empty_dir:
    os.chdir(_empty_dir)
    try:
        from app.database.connection import engine as application_engine
        from app.database.connection import get_db
        from app.main import app
        from app.models.user import User
    finally:
        os.chdir(_original_cwd)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


def _assert_isolated_sqlite(engine: Engine) -> None:
    """Fail closed if a test engine is not the in-memory SQLite engine."""
    assert engine.dialect.name == "sqlite", "Auth tests must use SQLite."
    assert engine.url.database == ":memory:", (
        "Auth tests must use an in-memory database."
    )
    assert engine.url.host is None, "Auth tests must not target a DB host."


@pytest.fixture
def db_engine() -> Iterator[Engine]:
    test_engine = create_engine(
        TEST_DATABASE_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    _assert_isolated_sqlite(application_engine)
    _assert_isolated_sqlite(test_engine)

    # The authentication suite needs only users; avoid creating the other
    # application tables and avoid Alembic entirely.
    User.__table__.create(bind=test_engine)
    try:
        yield test_engine
    finally:
        User.__table__.drop(bind=test_engine)
        test_engine.dispose()


@pytest.fixture
def db_session_factory(db_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=db_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


@pytest.fixture
def db_session(db_session_factory: sessionmaker[Session]) -> Iterator[Session]:
    session = db_session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(
    db_session_factory: sessionmaker[Session],
) -> Iterator[TestClient]:
    missing_override = object()
    previous_override = app.dependency_overrides.get(get_db, missing_override)

    def override_get_db() -> Iterator[Session]:
        session = db_session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        if previous_override is missing_override:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous_override
