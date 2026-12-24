from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


def _engine_options() -> dict:
    options: dict = {"pool_pre_ping": True, "future": True}
    if settings.database_url.startswith("mysql"):
        # MySQL 会断开空闲超过 8 小时的连接，回收周期要短于该值
        options["pool_recycle"] = 3600
    return options


engine = create_engine(settings.database_url, **_engine_options())
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
