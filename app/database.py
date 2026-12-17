"""数据库连接、建表与会话依赖（T-08）。"""

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel

from app.config import settings


def _ensure_sqlite_dir(database_url: str) -> None:
    """sqlite:///data/fridgechef.db 这种相对路径，先把目录建出来。"""
    if database_url.startswith("sqlite:///") and ":memory:" not in database_url:
        Path(database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)


def make_engine(database_url: str | None = None) -> Engine:
    url = database_url or settings.database_url
    _ensure_sqlite_dir(url)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args)


engine = make_engine()


def init_db(target_engine: Engine | None = None) -> None:
    """建表；导入 models 让 SQLModel.metadata 知道全部表。"""
    from app import models  # noqa: F401

    SQLModel.metadata.create_all(target_engine or engine)


def get_session() -> Generator[Session, None, None]:
    """FastAPI 依赖：请求结束后自动关 session。"""
    with Session(engine) as session:
        yield session
