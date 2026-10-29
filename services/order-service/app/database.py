from database.config import DatabaseSettings
from database.session import create_database_engine


def create_service_engine(settings: DatabaseSettings):
    return create_database_engine(settings)
