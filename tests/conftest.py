"""Pytest fixtures providing isolated in-memory database, mock Redis, and FastAPI TestClient."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, InMemoryRedisFallback, get_db, reset_redis_client
from app.main import app
from app.services.alerting import alerting_service
from app.services.fx_provider import fx_service


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    """Create a clean in-memory SQLite database per test function."""
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    fake_redis = InMemoryRedisFallback()
    reset_redis_client(fake_redis)
    fx_service.breaker.force_reset()
    fx_service.set_chaos_outage(False)
    alerting_service.set_webhook_chaos(False)

    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=test_engine)


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """Provide FastAPI TestClient wired to the isolated test DB session and in-memory Redis."""

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
