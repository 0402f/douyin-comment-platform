from datetime import datetime

from pydantic import BaseModel, Field


class TrendPoint(BaseModel):
    date: str
    count: int


class TopVideo(BaseModel):
    aweme_id: str
    desc: str = ""
    author_name: str | None = None
    comment_count: int = 0


class RecentComment(BaseModel):
    comment_id: str
    aweme_id: str
    content: str
    user_name: str | None = None
    user_avatar: str | None = None
    ip_label: str | None = None
    digg_count: int = 0
    reply_count: int = 0
    create_time: datetime | None = None
    video_desc: str = ""
    task_names: list[str] = Field(default_factory=list)
    task_ids: list[int] = Field(default_factory=list)


class Overview(BaseModel):
    task_total: int
    running_task: int
    comment_total: int
    video_total: int
    today_comment: int
    trend: list[TrendPoint]
    top_videos: list[TopVideo]
    recent_comments: list[RecentComment] = Field(default_factory=list)
