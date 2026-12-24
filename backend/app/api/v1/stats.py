from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.comment import Comment, TaskComment
from app.models.task import Task, TaskStatus
from app.models.video import Video
from app.schemas.stats import Overview

router = APIRouter(prefix="/stats", tags=["stats"])

TREND_DAYS = 7
RECENT_LIMIT = 8


@router.get("/overview", response_model=Overview)
def overview(db: Session = Depends(get_db)) -> dict:
    today = date.today()
    start_day = today - timedelta(days=TREND_DAYS - 1)
    start_at = datetime.combine(start_day, time.min)

    task_total = db.scalar(select(func.count()).select_from(Task)) or 0
    running_task = (
        db.scalar(
            select(func.count()).select_from(Task).where(Task.status == TaskStatus.RUNNING.value)
        )
        or 0
    )
    comment_total = db.scalar(select(func.count()).select_from(Comment)) or 0
    video_total = db.scalar(select(func.count()).select_from(Video)) or 0
    today_comment = (
        db.scalar(
            select(func.count())
            .select_from(Comment)
            .where(Comment.collected_at >= datetime.combine(today, time.min))
        )
        or 0
    )

    rows = db.execute(
        select(func.date(Comment.collected_at).label("day"), func.count().label("cnt"))
        .where(Comment.collected_at >= start_at)
        .group_by("day")
    ).all()
    counted = {row.day: row.cnt for row in rows}
    trend = [
        {
            "date": (start_day + timedelta(days=offset)).strftime("%m-%d"),
            "count": counted.get(start_day + timedelta(days=offset), 0),
        }
        for offset in range(TREND_DAYS)
    ]

    top_videos = db.scalars(
        select(Video).order_by(Video.comment_count.desc()).limit(5)
    ).all()

    recent_rows = db.scalars(
        select(Comment)
        .where(Comment.parent_id.is_(None))
        .order_by(Comment.create_time.desc(), Comment.id.desc())
        .limit(RECENT_LIMIT)
    ).all()

    recent_ids = [item.comment_id for item in recent_rows]
    recent_task_map: dict[str, list[tuple[int, str]]] = {}
    if recent_ids:
        task_rows = db.execute(
            select(TaskComment.comment_id, Task.id, Task.name)
            .join(Task, Task.id == TaskComment.task_id)
            .where(TaskComment.comment_id.in_(recent_ids))
        ).all()
        for comment_id, task_id, task_name in task_rows:
            recent_task_map.setdefault(comment_id, []).append((task_id, task_name))

    recent_aweme_ids = {item.aweme_id for item in recent_rows}
    recent_video_map: dict[str, Video] = {}
    if recent_aweme_ids:
        for video in db.scalars(select(Video).where(Video.aweme_id.in_(recent_aweme_ids))).all():
            recent_video_map[video.aweme_id] = video

    recent_comments = []
    for item in recent_rows:
        links = recent_task_map.get(item.comment_id, [])
        video = recent_video_map.get(item.aweme_id)
        recent_comments.append(
            {
                "comment_id": item.comment_id,
                "aweme_id": item.aweme_id,
                "content": item.content,
                "user_name": item.user_name,
                "user_avatar": item.user_avatar,
                "ip_label": item.ip_label,
                "digg_count": item.digg_count,
                "reply_count": item.reply_count,
                "create_time": item.create_time,
                "video_desc": video.desc if video and video.desc else "",
                "task_names": [name for _, name in links],
                "task_ids": [task_id for task_id, _ in links],
            }
        )

    return {
        "task_total": task_total,
        "running_task": running_task,
        "comment_total": comment_total,
        "video_total": video_total,
        "today_comment": today_comment,
        "trend": trend,
        "top_videos": [
            {
                "aweme_id": video.aweme_id,
                "desc": video.desc,
                "author_name": video.author_name,
                "comment_count": video.comment_count,
            }
            for video in top_videos
        ],
        "recent_comments": recent_comments,
    }
