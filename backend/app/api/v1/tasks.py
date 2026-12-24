from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.task import Task
from app.schemas.common import Page
from app.schemas.task import (
    ActionIn,
    ShardOut,
    TaskCreate,
    TaskDeleteOut,
    TaskDetail,
    TaskOut,
)
from app.services import task_service

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("", response_model=TaskOut, status_code=201)
def create_task(payload: TaskCreate, db: Session = Depends(get_db)) -> dict:
    try:
        task = task_service.create_task(db, payload)
    except task_service.TaskError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return task_service.task_summary(db, task)


@router.get("", response_model=Page[TaskOut])
def list_tasks(
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict:
    filters = []
    if status:
        filters.append(Task.status == status)

    total = db.scalar(select(func.count()).select_from(Task).where(*filters)) or 0
    items = db.scalars(
        select(Task)
        .where(*filters)
        .order_by(Task.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return {"items": [task_service.task_summary(db, task) for task in items], "total": total}


@router.get("/{task_id}", response_model=TaskDetail)
def get_task(task_id: int, db: Session = Depends(get_db)) -> dict:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")

    data = task_service.task_summary(db, task)
    data["shards"] = [ShardOut.model_validate(shard).model_dump() for shard in task.shards]
    return data


@router.post("/{task_id}/actions", response_model=TaskOut)
def act(task_id: int, payload: ActionIn, db: Session = Depends(get_db)) -> dict:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")

    try:
        if payload.action in ("start", "resume"):
            task = task_service.start_task(db, task)
        else:
            task = task_service.pause_task(db, task)
    except task_service.TaskError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return task_service.task_summary(db, task)


@router.delete("/{task_id}", response_model=TaskDeleteOut)
def delete_task(task_id: int, db: Session = Depends(get_db)) -> dict:
    """删除任务及其独占评论；被其他任务引用的评论保留。"""
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")

    try:
        return task_service.delete_task(db, task)
    except task_service.TaskError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
