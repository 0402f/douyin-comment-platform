import re

import httpx
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, aliased

from app.models.comment import Comment, ReplyJob, TaskComment
from app.models.task import ShardStatus, Task, TaskShard, TaskStatus
from app.models.video import Video
from app.schemas.task import TaskCreate, TaskOut

_VIDEO_ID_PATTERN = re.compile(r"(?:video|note|share/video)/(\d{6,})")
_RAW_ID_PATTERN = re.compile(r"^(\d{6,})$")
_SHORT_LINK_PATTERN = re.compile(r"https?://v\.douyin\.com/[A-Za-z0-9_-]+/?")
_SHORT_LINK_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)


class TaskError(RuntimeError):
    """任务编排中的业务错误，最终以 400 返回。"""


def _extract_aweme_id(text: str) -> str | None:
    matched = _VIDEO_ID_PATTERN.search(text)
    return matched.group(1) if matched else None


def _expand_short_link(short_url: str) -> str:
    """请求 v.douyin.com 短链，从 302 跳转地址中解析作品 ID。"""
    try:
        with httpx.Client(
            follow_redirects=False, timeout=10.0, headers={"User-Agent": _SHORT_LINK_UA}
        ) as client:
            response = client.get(short_url)
    except httpx.HTTPError as exc:
        raise TaskError(f"短链展开失败：{exc}") from exc

    location = response.headers.get("location", "")
    aweme_id = _extract_aweme_id(location)
    if aweme_id:
        return aweme_id

    raise TaskError("短链已访问但未解析出作品 ID，请改用网页版作品链接")


def resolve_aweme_ids(target_value: str) -> list[str]:
    """从作品链接、分享文案（含短链）或纯 ID 中解析作品 ID。"""
    value = target_value.strip()
    raw_match = _RAW_ID_PATTERN.match(value)
    if raw_match:
        return [raw_match.group(1)]

    aweme_id = _extract_aweme_id(value)
    if aweme_id:
        return [aweme_id]

    short_match = _SHORT_LINK_PATTERN.search(value)
    if short_match:
        return [_expand_short_link(short_match.group(0))]

    raise TaskError("无法从目标中解析作品 ID，请粘贴作品链接或作品 ID")


def create_task(db: Session, payload: TaskCreate) -> Task:
    if payload.target_type.value != "video":
        raise TaskError("当前版本仅支持以「单个作品」为采集目标")
    resolve_aweme_ids(payload.target_value)

    task = Task(
        name=payload.name,
        target_type=payload.target_type.value,
        target_value=payload.target_value,
        mode=payload.mode,
        max_pages=payload.max_pages,
        fetch_replies=payload.fetch_replies,
        status=TaskStatus.PENDING.value,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def start_task(db: Session, task: Task) -> Task:
    """建分片、置为运行态，再把任务投递到队列。"""
    if task.status == TaskStatus.RUNNING.value:
        raise TaskError("任务已在运行中")

    aweme_ids = resolve_aweme_ids(task.target_value)
    existing = {shard.aweme_id for shard in task.shards}
    for aweme_id in aweme_ids:
        if aweme_id not in existing:
            db.add(TaskShard(task_id=task.id, aweme_id=aweme_id))

    # 失败的分片重新置为待采集，允许重启后继续跑
    for shard in task.shards:
        if shard.status == ShardStatus.FAILED.value:
            shard.status = ShardStatus.PENDING.value
            shard.error = None

    # 失败的回复任务同样重置，重启后从 cursor 断点继续
    db.execute(
        update(ReplyJob)
        .where(ReplyJob.task_id == task.id, ReplyJob.status == "failed")
        .values(status="pending", error=None)
    )

    task.status = TaskStatus.RUNNING.value
    task.error = None
    task.cooldown_until = None
    task.cooldown_count = 0
    task.cooldown_kind = None
    db.commit()
    db.refresh(task)

    from app.workers.crawl_tasks import dispatch_task

    try:
        dispatch_task(task.id)
    except Exception as exc:
        task.status = TaskStatus.FAILED.value
        task.error = f"任务队列不可用：{exc}"
        db.commit()
        raise TaskError(task.error) from exc

    return task


def pause_task(db: Session, task: Task) -> Task:
    if task.status not in (
        TaskStatus.RUNNING.value,
        TaskStatus.COOLDOWN.value,
        TaskStatus.VERIFYING.value,
    ):
        raise TaskError("只有运行中、冷却中或等待验证的任务可以暂停")
    task.status = TaskStatus.PAUSED.value
    task.cooldown_until = None
    task.cooldown_kind = None
    db.commit()
    db.refresh(task)
    return task


def delete_task(db: Session, task: Task) -> dict:
    """删除任务及其评论。

    同一条评论可能被多个任务采集（task_comments 多对多）：
    只删除仅属于当前任务的评论，仍被其他任务引用的评论保留。
    """
    if task.status == TaskStatus.RUNNING.value:
        raise TaskError("任务正在运行中，请先暂停后再删除")

    task_id = task.id
    aweme_ids = {shard.aweme_id for shard in task.shards}

    total_linked = (
        db.scalar(
            select(func.count()).select_from(TaskComment).where(TaskComment.task_id == task_id)
        )
        or 0
    )
    other_link = aliased(TaskComment)
    # 仅被当前任务引用、没有其他任务引用的评论
    exclusive_ids = db.scalars(
        select(TaskComment.comment_id)
        .where(
            TaskComment.task_id == task_id,
            ~select(other_link.id)
            .where(
                other_link.comment_id == TaskComment.comment_id,
                other_link.task_id != task_id,
            )
            .exists(),
        )
    ).all()

    deleted_comments = 0
    chunk_size = 500
    for start in range(0, len(exclusive_ids), chunk_size):
        chunk = exclusive_ids[start : start + chunk_size]
        # 父评论被删且没有被其他任务引用的回复一并清理，避免留下孤立回复
        orphan_replies = db.scalars(
            select(Comment.comment_id).where(
                Comment.parent_id.in_(chunk),
                ~select(other_link.id)
                .where(
                    other_link.comment_id == Comment.comment_id,
                    other_link.task_id != task_id,
                )
                .exists(),
            )
        ).all()
        ids_to_delete = list(set(chunk) | set(orphan_replies))
        if not ids_to_delete:
            continue
        result = db.execute(delete(Comment).where(Comment.comment_id.in_(ids_to_delete)))
        deleted_comments += result.rowcount or 0

    deleted_reply_jobs = (
        db.execute(delete(ReplyJob).where(ReplyJob.task_id == task_id)).rowcount or 0
    )
    db.execute(delete(TaskComment).where(TaskComment.task_id == task_id))
    db.execute(delete(TaskShard).where(TaskShard.task_id == task_id))
    db.execute(delete(Task).where(Task.id == task_id))
    db.flush()

    # 重新统计作品剩余评论数；没有评论残留时清理作品记录
    for aweme_id in aweme_ids:
        remaining = (
            db.scalar(
                select(func.count()).select_from(Comment).where(Comment.aweme_id == aweme_id)
            )
            or 0
        )
        video = db.get(Video, aweme_id)
        if video is None:
            continue
        if remaining == 0:
            db.delete(video)
        else:
            video.comment_count = remaining

    db.commit()
    return {
        "task_id": task_id,
        "deleted_comments": deleted_comments,
        "kept_comments": max(0, total_linked - len(exclusive_ids)),
        "deleted_reply_jobs": deleted_reply_jobs,
    }


def task_summary(db: Session, task: Task) -> dict:
    """补充列表与详情都要用的聚合字段。"""
    total_shards = len(task.shards)
    finished_shards = sum(1 for shard in task.shards if shard.status == ShardStatus.DONE.value)

    comment_count = (
        db.scalar(
            select(func.count()).select_from(TaskComment).where(TaskComment.task_id == task.id)
        )
        or 0
    )
    reply_total = (
        db.scalar(select(func.count()).select_from(ReplyJob).where(ReplyJob.task_id == task.id))
        or 0
    )
    reply_done = (
        db.scalar(
            select(func.count())
            .select_from(ReplyJob)
            .where(
                ReplyJob.task_id == task.id,
                ReplyJob.status.in_(("done", "failed")),
            )
        )
        or 0
    )

    video_total = max((shard.total_comments for shard in task.shards), default=0)

    summary = TaskOut.model_validate(task).model_dump()
    summary.update(
        total_shards=total_shards,
        finished_shards=finished_shards,
        comment_count=comment_count,
        video_total=video_total,
        platform_total=video_total,
        reply_total=reply_total,
        reply_done=reply_done,
    )
    return summary
