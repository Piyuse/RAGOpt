import os
import ssl
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.exc import ArgumentError


class DatabaseConfigurationError(Exception):
    pass


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    remote = os.getenv("RAGOPT_DATABASE_URL")
    if not remote and os.getenv("RAGOPT_HOSTED") == "1":
        remote = os.getenv("DATABASE_URL")
    connect_args = {"timeout": 3}
    if remote:
        try:
            url = make_url(remote)
        except (ArgumentError, ValueError):
            raise DatabaseConfigurationError("Set a valid PostgreSQL URL.") from None
        if url.get_backend_name() not in {"postgres", "postgresql"} or not url.host:
            raise DatabaseConfigurationError("The PostgreSQL URL must identify a remote PostgreSQL host.")
        url = url.set(drivername="postgresql+pg8000").difference_update_query({"sslmode", "channel_binding"})
    else:
        password = os.getenv("RAGOPT_DB_PASSWORD")
        if not password:
            raise DatabaseConfigurationError("Set RAGOPT_DB_PASSWORD in the backend environment.")
        url = URL.create(
            drivername="postgresql+pg8000",
            username=os.getenv("RAGOPT_DB_USER", "ragopt"),
            password=password,
            host=os.getenv("RAGOPT_DB_HOST", "127.0.0.1"),
            port=int(os.getenv("RAGOPT_DB_PORT", "5432")),
            database=os.getenv("RAGOPT_DB_NAME", "ragopt"),
        )

    if remote or os.getenv("RAGOPT_DB_TLS") == "1":
        connect_args["ssl_context"] = ssl.create_default_context()
    return create_engine(url, pool_pre_ping=True, connect_args=connect_args)


def check_database() -> None:
    with get_engine().connect() as connection:
        connection.execute(text("SELECT 1"))
