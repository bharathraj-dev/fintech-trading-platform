from collections.abc import Generator
from typing import Protocol

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from database.config import get_settings


class DatabaseConfig(Protocol):
    """The connection settings the engine actually reads.

    Each service carries these fields on its own settings class, so a structural type lets
    callers hand over the settings they already built instead of constructing a second
    `DatabaseSettings` from the same environment variables.
    """

    database_url: str
    database_pool_size: int
    database_max_overflow: int
    database_pool_timeout: int
    database_pool_recycle: int
    database_connect_timeout: int


def create_database_engine(settings: DatabaseConfig | None = None) -> Engine:
    active_settings = settings or get_settings()
    connect_args = {"connect_timeout": active_settings.database_connect_timeout}
    return create_engine(
        active_settings.database_url,
        pool_pre_ping=True,
        pool_size=active_settings.database_pool_size,
        max_overflow=active_settings.database_max_overflow,
        pool_timeout=active_settings.database_pool_timeout,
        pool_recycle=active_settings.database_pool_recycle,
        connect_args=connect_args,
    )


engine = create_database_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


def get_session() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()