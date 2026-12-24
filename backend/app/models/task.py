import enum
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin


class TaskStatus(str, enum.Enum):
    """任务状态机：pending → running → done，可被暂停、冷却或失败。"""

    PENDING = "pending"
    RUNNING = "running"
    COOLDOWN = "cooldown"
    PAUSED = "paused"
    DONE = "done"
    FAILED = "failed"
    VERIFYING = "verifying"


class TargetType(str, enum.Enum):
    VIDEO = "video"
    USER = "user"
    KEYWORD = "keyword"


class ShardStatus(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class Task(TimestampMixin, Base):
    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    target_type: Mapped[str] = mapped_column(String(16), default=TargetType.VIDEO.value)
    target_value: Mapped[str] = mapped_column(String(512), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="full")
    max_pages: Mapped[int] = mapped_column(Integer, default=20)
    status: Mapped[str] = mapped_column(String(16), default=TaskStatus.PENDING.value, index=True)
    priority: Mapped[int] = mapped_column(Integer, default=5)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    # 命中风控后的冷却截止时间、连续冷却次数与冷却类型（risk=普通风控 / slide=滑块验证）
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    cooldown_count: Mapped[int] = mapped_column(Integer, default=0)
    cooldown_kind: Mapped[str | None] = mapped_column(String(16), default=None)
    # 是否采集二级回复；关闭后只采一级评论，速度提升数倍
    fetch_replies: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")

    shards: Mapped[list["TaskShard"]] = relationship(
        back_populates="task", cascade="all, delete-orphan", order_by="TaskShard.id"
    )


class TaskShard(Base):
    """一个分片对应一个作品的采集断点，cursor 即续采位置。"""

    __tablename__ = "task_shards"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    aweme_id: Mapped[str] = mapped_column(String(64), nullable=False)
    cursor: Mapped[int] = mapped_column(Integer, default=0)
    page_no: Mapped[int] = mapped_column(Integer, default=0)
    fetched: Mapped[int] = mapped_column(Integer, default=0)
    # 接口返回的视频评论总数（含回复），用于展示采集覆盖率
    total_comments: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default=ShardStatus.PENDING.value)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    task: Mapped[Task] = relationship(back_populates="shards")
