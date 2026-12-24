from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.comment import Comment, TaskComment
from app.models.task import Task, TaskShard
from app.models.video import Video
from app.schemas.comment import CommentOut, TaskCommentStat
from app.schemas.common import Page

router = APIRouter(prefix="/comments", tags=["comments"])


@router.get("/task-summary", response_model=list[TaskCommentStat])
def comment_task_summary(db: Session = Depends(get_db)) -> list[dict]:
    """按任务统计评论数量（总数 / 一级 / 回复），用于评论库按任务分组展示。"""
    rows = db.execute(
        select(
            Task.id,
            Task.name,
            Task.status,
            Task.target_value,
            Task.updated_at,
            func.count(TaskComment.id).label("total"),
            func.coalesce(
                func.sum(case((Comment.parent_id.is_(None), 1), else_=0)), 0
            ).label("top_count"),
            func.coalesce(
                func.sum(case((Comment.parent_id.is_not(None), 1), else_=0)), 0
            ).label("reply_count"),
        )
        .outerjoin(TaskComment, TaskComment.task_id == Task.id)
        .outerjoin(Comment, Comment.comment_id == TaskComment.comment_id)
        .group_by(Task.id, Task.name, Task.status, Task.target_value, Task.updated_at)
        .order_by(Task.id.desc())
    ).all()

    task_ids = [row[0] for row in rows]
    aweme_map: dict[int, list[str]] = {}
    if task_ids:
        shard_rows = db.execute(
            select(TaskShard.task_id, TaskShard.aweme_id).where(TaskShard.task_id.in_(task_ids))
        ).all()
        for task_id, aweme_id in shard_rows:
            aweme_map.setdefault(task_id, []).append(aweme_id)

    aweme_ids = {aweme_id for ids in aweme_map.values() for aweme_id in ids}
    video_map: dict[str, Video] = {}
    if aweme_ids:
        for video in db.scalars(select(Video).where(Video.aweme_id.in_(aweme_ids))).all():
            video_map[video.aweme_id] = video

    result = []
    for row in rows:
        task_id = row[0]
        ids = aweme_map.get(task_id, [])
        video_desc = ""
        for aweme_id in ids:
            video = video_map.get(aweme_id)
            if video and video.desc:
                video_desc = video.desc
                break
        result.append(
            {
                "task_id": task_id,
                "task_name": row[1],
                "status": row[2],
                "target_value": row[3],
                "updated_at": row[4],
                "total": int(row[5] or 0),
                "top_count": int(row[6] or 0),
                "reply_count": int(row[7] or 0),
                "aweme_ids": ids,
                "video_desc": video_desc,
            }
        )
    return result


@router.get("", response_model=Page[CommentOut])
def list_comments(
    task_id: int | None = Query(default=None),
    aweme_id: str | None = Query(default=None),
    q: str | None = Query(default=None),
    parent_id: str | None = Query(default=None),
    only_top: bool = Query(default=False),
    sort: str = Query(default="time", pattern="^(time|digg)$"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict:
    filters = []
    if only_top:
        filters.append(Comment.parent_id.is_(None))
    if task_id:
        filters.append(
            Comment.comment_id.in_(
                select(TaskComment.comment_id).where(TaskComment.task_id == task_id)
            )
        )
    if aweme_id:
        filters.append(Comment.aweme_id == aweme_id)
    if parent_id:
        filters.append(Comment.parent_id == parent_id)
    if q:
        pattern = f"%{q}%"
        filters.append(or_(Comment.content.ilike(pattern), Comment.user_name.ilike(pattern)))

    total = db.scalar(select(func.count()).select_from(Comment).where(*filters)) or 0

    order = Comment.digg_count.desc() if sort == "digg" else Comment.create_time.desc()
    order_by = [order] if sort == "digg" else [Comment.create_time.is_(None), order]
    items = db.scalars(
        select(Comment).where(*filters).order_by(*order_by).offset((page - 1) * size).limit(size)
    ).all()

    comment_ids = [item.comment_id for item in items]
    task_map: dict[str, list[tuple[int, str]]] = {}
    if comment_ids:
        rows = db.execute(
            select(TaskComment.comment_id, Task.id, Task.name)
            .join(Task, Task.id == TaskComment.task_id)
            .where(TaskComment.comment_id.in_(comment_ids))
        ).all()
        for comment_id, task_id, task_name in rows:
            task_map.setdefault(comment_id, []).append((task_id, task_name))

    aweme_ids = {item.aweme_id for item in items}
    video_map: dict[str, Video] = {}
    if aweme_ids:
        for video in db.scalars(select(Video).where(Video.aweme_id.in_(aweme_ids))).all():
            video_map[video.aweme_id] = video

    result = []
    for item in items:
        data = CommentOut.model_validate(item).model_dump()
        links = task_map.get(item.comment_id, [])
        data["task_names"] = [name for _, name in links]
        data["task_ids"] = [task_id for task_id, _ in links]
        video = video_map.get(item.aweme_id)
        data["video_desc"] = video.desc if video and video.desc else ""
        data["video_author"] = video.author_name if video else None
        result.append(data)

    return {"items": result, "total": total}
