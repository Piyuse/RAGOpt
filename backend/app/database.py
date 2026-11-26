import os
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL


class DatabaseConfigurationError(Exception):
    pass


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    password = os.getenv("RAGOPT_DB_PASSWORD")
    if not password:
        raise DatabaseConfigurationError("Set RAGOPT_DB_PASSWORD in the backend environment.")
    url = URL.create(
        drivername="postgresql+pg8000",
        username="ragopt",
        password=password,
        host="127.0.0.1",
        port=5432,
        database="ragopt",
    )
    return create_engine(url, pool_pre_ping=True, connect_args={"timeout": 3})


def check_database() -> None:
    with get_engine().connect() as connection:
        connection.execute(text("SELECT 1"))
