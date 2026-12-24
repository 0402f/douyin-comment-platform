from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin


class Comment(Base):
    """一级评论与二级回复同表，parent_id 为空表示一级评论。"""

    __tablename__ = "comments"
    __table_args__ = (
        UniqueConstraint("comment_id", name="uq_comments_comment_id"),
        Index("ix_comments_aweme_time", "aweme_id", "create_time"),
        Index("ix_comments_parent", "parent_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    comment_id: Mapped[str] = mapped_column(String(64), nullable=False)
    aweme_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    parent_id: Mapped[str | None] = mapped_column(String(64), default=None)

    # 评论用户信息
    user_id: Mapped[str | None] = mapped_column(String(64), default=None)
    user_name: Mapped[str | None] = mapped_column(String(128), default=None)
    user_avatar: Mapped[str | None] = mapped_column(Text, default=None)
    user_unique_id: Mapped[str | None] = mapped_column(String(64), default=None)
    user_sec_uid: Mapped[str | None] = mapped_column(String(128), default=None)
    user_signature: Mapped[str | None] = mapped_column(Text, default=None)

    # 评论内容与互动数据
    content: Mapped[str] = mapped_column(Text, default="")
    digg_count: Mapped[int] = mapped_column(Integer, default=0)
    reply_count: Mapped[int] = mapped_column(Integer, default=0)
    ip_label: Mapped[str | None] = mapped_column(String(32), default=None)
    is_author: Mapped[bool] = mapped_column(Boolean, default=False)
    is_hot: Mapped[bool] = mapped_column(Boolean, default=False)

    # 二级回复指向
    reply_to_comment_id: Mapped[str | None] = mapped_column(String(64), default=None)
    reply_to_user_name: Mapped[str | None] = mapped_column(String(128), default=None)

    # 评论图片、表情与原始数据，便于后续数据分析
    images: Mapped[str | None] = mapped_column(Text, default=None)
    sticker: Mapped[str | None] = mapped_column(Text, default=None)
    raw: Mapped[dict | None] = mapped_column(JSON, default=None)

    create_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class TaskComment(Base):
    """任务与评论的多对多关联，一条评论可被多个任务采集。"""

    __tablename__ = "task_comments"
    __table_args__ = (
        UniqueConstraint("task_id", "comment_id", name="uq_task_comments"),
        Index("ix_task_comments_comment", "comment_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    comment_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ReplyJob(TimestampMixin, Base):
    """二级回复抓取任务：一条带回复的一级评论对应一个 job，cursor 支持断点续采。"""

    __tablename__ = "reply_jobs"
    __table_args__ = (
        UniqueConstraint("task_id", "parent_comment_id", name="uq_reply_jobs"),
        Index("ix_reply_jobs_status", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    aweme_id: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_comment_id: Mapped[str] = mapped_column(String(64), nullable=False)
    cursor: Mapped[int] = mapped_column(Integer, default=0)
    fetched: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, default=None)
