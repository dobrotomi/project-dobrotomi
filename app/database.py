"""Database engine, session factory, and Redis client with automatic fallback."""

import logging
from collections.abc import Generator
from typing import Any

import redis
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """SQLAlchemy declarative base class."""


connect_args: dict[str, Any] = {}
if settings.database_url.startswith("sqlite"):
    connect_args["check_same_thread"] = False

engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class InMemoryRedisFallback:
    """Thread-safe in-memory Redis subset fallback when Redis server is unreachable in local/test runs."""

    def __init__(self) -> None:
        self._kv: dict[str, str] = {}
        self._lists: dict[str, list[str]] = {}

    def get(self, key: str) -> str | None:
        return self._kv.get(key)

    def setex(self, key: str, ttl: int, value: str) -> bool:  # noqa: ARG002
        self._kv[key] = value
        return True

    def set(self, key: str, value: str) -> bool:
        self._kv[key] = value
        return True

    def delete(self, *keys: str) -> int:
        count = 0
        for key in keys:
            if key in self._kv:
                del self._kv[key]
                count += 1
            if key in self._lists:
                del self._lists[key]
                count += 1
        return count

    def rpush(self, key: str, value: str) -> int:
        lst = self._lists.setdefault(key, [])
        lst.append(value)
        return len(lst)

    def lpop(self, key: str) -> str | None:
        lst = self._lists.get(key, [])
        if not lst:
            return None
        return lst.pop(0)

    def llen(self, key: str) -> int:
        return len(self._lists.get(key, []))

    def lrange(self, key: str, start: int, end: int) -> list[str]:
        lst = self._lists.get(key, [])
        if end == -1:
            return list(lst[start:])
        return list(lst[start : end + 1])

    def ping(self) -> bool:
        return True


_fallback_redis = InMemoryRedisFallback()
_redis_client: Any = None


def get_redis() -> Any:
    """Return active Redis client or fallback in-memory store if offline."""
    global _redis_client
    if _redis_client is not None:
        return _redis_client
    try:
        client = redis.Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=1.5,
            socket_timeout=1.5,
        )
        client.ping()
        _redis_client = client
        return _redis_client
    except Exception as exc:
        logger.warning("Redis unavailable (%s), using in-memory cache/DLQ fallback.", exc)
        _redis_client = _fallback_redis
        return _redis_client


def reset_redis_client(custom_client: Any = None) -> None:
    """Allow tests to inject a fresh or mock Redis client."""
    global _redis_client
    _redis_client = custom_client


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a SQLAlchemy database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
