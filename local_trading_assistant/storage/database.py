from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.storage.models import Base


def create_database_engine(url: str, echo: bool = False) -> Engine:
    sqlite = url.startswith("sqlite")
    file_sqlite = url.startswith("sqlite:///") and ":memory:" not in url
    if url.startswith("sqlite:///"):
        raw_path = url.removeprefix("sqlite:///")
        Path(raw_path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        url,
        echo=echo,
        pool_pre_ping=True,
        connect_args=(
            {"timeout": 30, "check_same_thread": False}
            if sqlite
            else {}
        ),
    )
    if sqlite:
        _configure_sqlite(engine, use_wal=file_sqlite)
    return engine


def _configure_sqlite(engine: Engine, *, use_wal: bool) -> None:
    @event.listens_for(engine, "connect")
    def set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.execute("PRAGMA foreign_keys=ON")
            if use_wal:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()


def initialize_database(engine: Engine) -> None:
    Base.metadata.create_all(engine)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)
