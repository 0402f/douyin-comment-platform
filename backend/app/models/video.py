from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Video(Base):
    __tablename__ = "videos"

    aweme_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    desc: Mapped[str] = mapped_column(Text, default="")
    author_id: Mapped[str | None] = mapped_column(String(64), default=None)
    author_name: Mapped[str | None] = mapped_column(String(128), default=None)
    author_avatar: Mapped[str | None] = mapped_column(Text, default=None)
    cover_url: Mapped[str | None] = mapped_column(Text, default=None)
    iframe_url: Mapped[str | None] = mapped_column(String(512), default=None)
    duration: Mapped[int] = mapped_column(Integer, default=0)
    comment_count: Mapped[int] = mapped_column(Integer, default=0)
    digg_count: Mapped[int] = mapped_column(BigInteger, default=0)
    collect_count: Mapped[int] = mapped_column(BigInteger, default=0)
    share_count: Mapped[int] = mapped_column(BigInteger, default=0)
    publish_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    detail_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    raw: Mapped[dict | None] = mapped_column(JSON, default=None)
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
