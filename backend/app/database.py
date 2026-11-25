import os
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    url = URL.create(
        drivername="postgresql+pg8000",
        username="ragopt",
        password=os.environ["RAGOPT_DB_PASSWORD"],
        host="127.0.0.1",
        port=5432,
        database="ragopt",
    )
    return create_engine(url, pool_pre_ping=True, connect_args={"timeout": 3})


def check_database() -> None:
    with get_engine().connect() as connection:
        connection.execute(text("SELECT 1"))
