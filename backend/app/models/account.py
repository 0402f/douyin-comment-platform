from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin


class Account(TimestampMixin, Base):
    """抖音账号池，Cookie 失效或命中风控时冻结。"""

    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nickname: Mapped[str] = mapped_column(String(128), default="")
    cookie: Mapped[str] = mapped_column(Text, default="")
    # Playwright storage_state 的 JSON 字符串，含 localStorage（msToken、webid 等）
    # 抖音登录态可达数百 KB，MySQL 下必须用 LONGTEXT，TEXT 只有 64KB
    storage_state: Mapped[str | None] = mapped_column(
        Text().with_variant(LONGTEXT, "mysql"), default=None
    )
    ttwid: Mapped[str | None] = mapped_column(String(256), default=None)
    ms_token: Mapped[str | None] = mapped_column(String(256), default=None)
    status: Mapped[str] = mapped_column(String(16), default="active")
    risk_level: Mapped[int] = mapped_column(Integer, default=0)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class Proxy(TimestampMixin, Base):
    __tablename__ = "proxies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    url: Mapped[str] = mapped_column(String(256), nullable=False)
    region: Mapped[str | None] = mapped_column(String(64), default=None)
    status: Mapped[str] = mapped_column(String(16), default="active")
    fail_count: Mapped[int] = mapped_column(Integer, default=0)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
