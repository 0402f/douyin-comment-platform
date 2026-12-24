"""视频详情懒加载与封面缓存。"""

import logging
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.crawler.client import DEFAULT_HEADERS
from app.crawler.video_detail import fetch_video_detail
from app.models.account import Account
from app.models.video import Video

logger = logging.getLogger(__name__)

MEDIA_DIR = Path(__file__).resolve().parents[2] / "media" / "covers"
MEDIA_DIR.mkdir(parents=True, exist_ok=True)

# 后台抓取状态：正在抓取的视频集合、最近一次失败时间（失败后短时间内不重复启动浏览器）
_fetching: set[str] = set()
_failed: dict[str, float] = {}
_fetch_lock = threading.Lock()
_FAIL_COOLDOWN_SECONDS = 30


def _active_account(db: Session) -> Account | None:
    return db.scalars(
        select(Account)
        .where(Account.status == "active")
        .order_by(Account.last_used_at.is_(None).desc(), Account.last_used_at.asc())
        .limit(1)
    ).first()


def refresh_video_detail(db: Session, aweme_id: str) -> Video | None:
    """通过视频页抓取详情并写入 videos 表；失败返回已有记录。"""
    video = db.get(Video, aweme_id)
    account = _active_account(db)
    try:
        detail = fetch_video_detail(
            aweme_id,
            cookie=account.cookie if account is not None else "",
            storage_state=account.storage_state if account is not None else None,
        )
    except Exception as exc:
        logger.warning("fetch video detail failed for %s: %s", aweme_id, exc)
        return video

    if not detail.get("desc") and not detail.get("cover_url"):
        return video

    if video is None:
        video = Video(aweme_id=aweme_id)
        db.add(video)
    video.desc = detail.get("desc") or video.desc or ""
    video.author_name = detail.get("author_name") or video.author_name
    video.author_avatar = detail.get("author_avatar") or video.author_avatar
    video.cover_url = detail.get("cover_url") or video.cover_url
    video.iframe_url = detail.get("iframe_url") or video.iframe_url
    video.duration = detail.get("duration") or video.duration or 0
    video.digg_count = detail.get("digg_count") or video.digg_count or 0
    video.collect_count = detail.get("collect_count") or video.collect_count or 0
    video.share_count = detail.get("share_count") or video.share_count or 0
    video.publish_time = detail.get("publish_time") or video.publish_time
    video.detail_fetched_at = datetime.now()
    db.commit()
    db.refresh(video)
    return video


def _fetch_in_background(aweme_id: str) -> None:
    db = SessionLocal()
    try:
        video = refresh_video_detail(db, aweme_id)
        if video is None or not (video.cover_url or video.desc):
            with _fetch_lock:
                _failed[aweme_id] = time.time()
    except Exception:
        logger.exception("background video detail fetch failed for %s", aweme_id)
        with _fetch_lock:
            _failed[aweme_id] = time.time()
    finally:
        db.close()
        with _fetch_lock:
            _fetching.discard(aweme_id)


def get_video_detail(
    db: Session, aweme_id: str, force: bool = False
) -> tuple[Video | None, bool]:
    """返回 (视频记录, 是否正在后台抓取)。

    首次访问不阻塞请求：启动后台线程用浏览器抓取视频页，前端轮询直到 pending 结束。
    """
    video = db.get(Video, aweme_id)
    with _fetch_lock:
        in_flight = aweme_id in _fetching
        # 已有完整详情：直接返回；若有刷新任务在跑则提示前端继续轮询拿最新数据
        if video is not None and video.cover_url and not force:
            return video, in_flight
        if not force:
            failed_at = _failed.get(aweme_id)
            if failed_at is not None and time.time() - failed_at < _FAIL_COOLDOWN_SECONDS:
                return video, False
            if in_flight:
                return video, True
        _failed.pop(aweme_id, None)
        if in_flight:
            return video, True
        _fetching.add(aweme_id)

    threading.Thread(
        target=_fetch_in_background,
        args=(aweme_id,),
        name=f"video-detail-{aweme_id}",
        daemon=True,
    ).start()
    return video, True


def get_cover_bytes(db: Session, aweme_id: str) -> tuple[bytes, str] | None:
    """返回封面图片字节与 media_type，优先读本地缓存。"""
    cached = list(MEDIA_DIR.glob(f"{aweme_id}.*"))
    if cached:
        path = cached[0]
        if path.suffix == ".webp":
            media_type = "image/webp"
        elif path.suffix == ".png":
            media_type = "image/png"
        else:
            media_type = "image/jpeg"
        return path.read_bytes(), media_type

    video = db.get(Video, aweme_id)
    if video is None or not video.cover_url:
        return None
    try:
        headers = dict(DEFAULT_HEADERS)
        headers["Referer"] = f"https://www.douyin.com/video/{aweme_id}"
        response = httpx.get(video.cover_url, headers=headers, timeout=15, follow_redirects=True)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("download cover failed for %s: %s", aweme_id, exc)
        return None

    content_type = response.headers.get("content-type", "image/jpeg").split(";")[0]
    ext = "webp" if "webp" in content_type else ("png" if "png" in content_type else "jpg")
    (MEDIA_DIR / f"{aweme_id}.{ext}").write_bytes(response.content)
    return response.content, content_type
