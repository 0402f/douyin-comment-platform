from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.video import Video
from app.schemas.comment import VideoDetailOut, VideoOut
from app.schemas.common import Page
from app.services import video_service

router = APIRouter(prefix="/videos", tags=["videos"])


@router.get("", response_model=Page[VideoOut])
def list_videos(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict:
    total = db.scalar(select(func.count()).select_from(Video)) or 0
    items = db.scalars(
        select(Video)
        .order_by(Video.comment_count.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return {"items": items, "total": total}


@router.get("/{aweme_id}", response_model=VideoDetailOut)
def get_video(
    aweme_id: str,
    refresh: bool = Query(default=False, description="忽略缓存与失败冷却，强制重新抓取"),
    db: Session = Depends(get_db),
) -> VideoDetailOut:
    """视频详情（标题、封面、作者、统计）。

    库里缺详情时不会阻塞请求：立即返回 pending=True 并在后台抓取，前端轮询直到就绪。
    """
    video, pending = video_service.get_video_detail(db, aweme_id, force=refresh)
    if video is None:
        if pending:
            return VideoDetailOut(aweme_id=aweme_id, pending=True)
        raise HTTPException(status_code=404, detail="视频详情抓取失败，请稍后重试")
    result = VideoDetailOut.model_validate(video)
    result.pending = pending
    return result


@router.get("/{aweme_id}/cover")
def get_video_cover(aweme_id: str, db: Session = Depends(get_db)) -> Response:
    """返回缓存后的视频封面图片，避免抖音封面 URL 过期。"""
    result = video_service.get_cover_bytes(db, aweme_id)
    if result is None:
        raise HTTPException(status_code=404, detail="封面不存在")
    content, media_type = result
    return Response(content=content, media_type=media_type)
