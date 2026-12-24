import json
from datetime import datetime


def _to_datetime(value: object) -> datetime | None:
    """把秒级时间戳转成本地时间（不带时区），与 MySQL DATETIME 对齐。"""
    if not value:
        return None
    try:
        return datetime.fromtimestamp(int(value))
    except (TypeError, ValueError, OSError):
        return None


def _first_url(media: object) -> str | None:
    """从抖音的图片/表情结构里取第一个可用地址。"""
    if not isinstance(media, dict):
        return None
    url_list = media.get("url_list")
    if isinstance(url_list, list) and url_list:
        return str(url_list[0])
    return None


def _resolve_reply_target(item: dict, reply_to_comment: dict) -> str | None:
    """二级回复指向的评论 ID：优先 reply_comment，其次 reply_to_reply_id / reply_id。"""
    target = str(reply_to_comment.get("cid") or "")
    if target:
        return target
    reply_to_reply_id = str(item.get("reply_to_reply_id") or "")
    if reply_to_reply_id and reply_to_reply_id != "0":
        return reply_to_reply_id
    reply_id = str(item.get("reply_id") or "")
    if reply_id and reply_id != "0":
        return reply_id
    return None


def _resolve_reply_user_name(reply_to_user: dict, reply_to_comment: dict) -> str | None:
    """被回复用户的昵称：优先 reply_to_user，其次 reply_comment.user。"""
    name = reply_to_user.get("nickname")
    if name:
        return name
    user = reply_to_comment.get("user")
    if isinstance(user, dict):
        return user.get("nickname")
    return None


def parse_comment(item: dict, aweme_id: str, parent_id: str | None = None) -> dict | None:
    """把接口原始评论对象拍平成入库字段，尽量保留分析所需信息。"""
    comment_id = str(item.get("cid") or "")
    if not comment_id:
        return None

    user = item.get("user")
    if not isinstance(user, dict):
        user = {}
    reply_to_user = item.get("reply_to_user")
    if not isinstance(reply_to_user, dict):
        reply_to_user = {}
    reply_to_comment = item.get("reply_comment")
    if not isinstance(reply_to_comment, dict):
        reply_to_comment = {}

    image_urls = []
    for image in item.get("image_list") or []:
        url = _first_url(image)
        if url:
            image_urls.append(url)

    sticker = item.get("sticker")
    sticker_url = _first_url(sticker.get("static_url")) if isinstance(sticker, dict) else None

    return {
        "comment_id": comment_id,
        "aweme_id": aweme_id,
        "parent_id": parent_id,
        "user_id": str(user.get("uid") or "") or None,
        "user_name": user.get("nickname"),
        "user_avatar": _first_url(user.get("avatar_thumb")),
        "user_unique_id": user.get("unique_id") or user.get("short_id"),
        "user_sec_uid": user.get("sec_uid"),
        "user_signature": user.get("signature"),
        "content": item.get("text") or "",
        "digg_count": int(item.get("digg_count") or 0),
        "reply_count": int(item.get("reply_comment_total") or 0),
        "ip_label": item.get("ip_label"),
        "is_author": bool(item.get("is_author")),
        "is_hot": bool(item.get("is_hot") or item.get("hot")),
        "reply_to_comment_id": _resolve_reply_target(item, reply_to_comment),
        "reply_to_user_name": _resolve_reply_user_name(reply_to_user, reply_to_comment),
        "images": json.dumps(image_urls, ensure_ascii=False) if image_urls else None,
        "sticker": sticker_url,
        "raw": item,
        "create_time": _to_datetime(item.get("create_time")),
    }


def parse_comment_page(
    raw: dict, aweme_id: str, parent_id: str | None = None
) -> tuple[list[dict], bool, int]:
    """返回（本页评论列表、是否还有下一页、下一次游标）。"""
    if not isinstance(raw, dict):
        return [], False, 0
    items = raw.get("comments") or []
    rows = [
        row
        for row in (parse_comment(item, aweme_id, parent_id) for item in items if isinstance(item, dict))
        if row is not None
    ]
    has_more = bool(raw.get("has_more"))
    next_cursor = int(raw.get("cursor") or 0)
    return rows, has_more, next_cursor
