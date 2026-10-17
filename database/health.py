from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class DatabaseHealth:
    status: str
    detail: str


def check_database_health(session: Session) -> DatabaseHealth:
    try:
        session.execute(text("SELECT 1"))
        return DatabaseHealth(status="healthy", detail="PostgreSQL connectivity verified")
    except SQLAlchemyError:
        session.rollback()
        return DatabaseHealth(status="unavailable", detail="PostgreSQL connectivity check failed")