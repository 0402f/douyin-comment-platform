from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    comment_id: str
    aweme_id: str
    parent_id: str | None = None
    user_id: str | None = None
    user_name: str | None = None
    user_avatar: str | None = None
    user_unique_id: str | None = None
    user_sec_uid: str | None = None
    user_signature: str | None = None
    content: str
    digg_count: int
    reply_count: int
    ip_label: str | None = None
    is_author: bool = False
    is_hot: bool = False
    reply_to_comment_id: str | None = None
    reply_to_user_name: str | None = None
    images: str | None = None
    sticker: str | None = None
    create_time: datetime | None = None
    collected_at: datetime
    task_names: list[str] = Field(default_factory=list)
    task_ids: list[int] = Field(default_factory=list)
    video_desc: str = ""
    video_author: str | None = None


class TaskCommentStat(BaseModel):
    task_id: int
    task_name: str
    status: str
    target_value: str
    video_desc: str = ""
    aweme_ids: list[str] = Field(default_factory=list)
    total: int = 0
    top_count: int = 0
    reply_count: int = 0
    updated_at: datetime


class VideoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    aweme_id: str
    desc: str = ""
    author_name: str | None = None
    comment_count: int = 0
    digg_count: int = 0
    collected_at: datetime


class VideoDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    aweme_id: str
    desc: str = ""
    author_name: str | None = None
    author_avatar: str | None = None
    cover_url: str | None = None
    iframe_url: str | None = None
    duration: int = 0
    comment_count: int = 0
    digg_count: int = 0
    collect_count: int = 0
    share_count: int = 0
    publish_time: datetime | None = None
    collected_at: datetime | None = None
    # 后台抓取视频详情期间为 True，前端据此轮询
    pending: bool = False
