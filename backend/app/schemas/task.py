from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.task import TargetType


class TaskCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    target_type: TargetType = TargetType.VIDEO
    target_value: str = Field(min_length=1, max_length=512)
    mode: str = Field(default="full", pattern="^(full|incremental)$")
    # 0 表示全量爬取：不限制页数，直到接口返回没有更多评论
    max_pages: int = Field(default=20, ge=0, le=20000)
    # 是否同时采集二级回复（仅一级评论模式可显著提速）
    fetch_replies: bool = True


class ShardOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    aweme_id: str
    page_no: int
    cursor: int
    fetched: int
    total_comments: int = 0
    status: str
    error: str | None = None


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    target_type: str
    target_value: str
    mode: str
    max_pages: int
    status: str
    priority: int
    error: str | None = None
    # 冷却中时的时间点与原因类型（risk=普通风控 / slide=滑块验证）
    cooldown_until: datetime | None = None
    cooldown_kind: str | None = None
    fetch_replies: bool = True
    created_at: datetime
    updated_at: datetime
    total_shards: int = 0
    finished_shards: int = 0
    comment_count: int = 0
    video_total: int = 0
    platform_total: int = 0
    reply_total: int = 0
    reply_done: int = 0


class TaskDetail(TaskOut):
    shards: list[ShardOut] = []


class ActionIn(BaseModel):
    action: str = Field(pattern="^(start|pause|resume)$")


class TaskDeleteOut(BaseModel):
    task_id: int
    deleted_comments: int = 0
    # 同时被其他任务采集、删除任务时保留下来的评论数
    kept_comments: int = 0
    deleted_reply_jobs: int = 0
