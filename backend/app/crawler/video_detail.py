"""通过视频页提取作品预览信息（标题、封面、作者、统计、iframe 播放页）。"""

import re
import time
from datetime import datetime

from playwright.sync_api import sync_playwright

from app.crawler.browser import launch_browser, new_browser_context

_VIDEO_PAGE = "https://www.douyin.com/video/{aweme_id}"

# 轮询页面是否已渲染出详情；命中验证码页时直接返回，避免白等
_READY_SCRIPT = """() => {
    const title = document.title || '';
    if (title.includes('验证码') || title.includes('安全验证')) return 'captcha';
    const cover = document.querySelector(
        'meta[property="lark:url:video_cover_image_url"], meta[name="lark:url:video_cover_image_url"]'
    );
    const body = document.body ? document.body.innerText : '';
    if (cover && cover.content && body.includes('发布时间：')) return 'ready';
    return '';
}"""

_EXTRACT_SCRIPT = """() => {
    const meta = {};
    document.querySelectorAll('meta').forEach((m) => {
        const key = m.getAttribute('property') || m.getAttribute('name');
        if (key) meta[key] = m.getAttribute('content') || '';
    });
    const avatar = document.querySelector('img[src*="aweme-avatar"], img[src*="avatar"]');
    const videoEl = document.querySelector('video');
    let durationProp = 0;
    if (videoEl && isFinite(videoEl.duration) && videoEl.duration > 0) {
        durationProp = Math.round(videoEl.duration);
    }
    return {
        title: document.title || '',
        meta,
        body: (document.body ? document.body.innerText : '').slice(0, 6000),
        avatar: avatar ? avatar.src : '',
        durationProp,
    };
}"""


def _to_count(text: str) -> int:
    text = text.strip()
    if text.endswith("万"):
        try:
            return int(float(text[:-1]) * 10000)
        except ValueError:
            return 0
    try:
        return int(text)
    except ValueError:
        return 0


def _parse_page_info(aweme_id: str, info: dict) -> dict:
    title = (info.get("title") or "").strip()
    desc = re.sub(r"\s*-\s*抖音\s*$", "", title)
    meta = info.get("meta") or {}
    cover_url = meta.get("lark:url:video_cover_image_url") or None
    iframe_url = (
        meta.get("lark:url:video_iframe_url") or f"https://www.douyin.com/light/{aweme_id}"
    )
    description = meta.get("description") or ""

    author_name = None
    matched = re.search(r"-\s*(.+?)于\d{8}发布在抖音", description)
    if matched:
        author_name = matched.group(1).strip()

    body = info.get("body") or ""
    duration = 0
    matched = re.search(r"\d{1,2}:\d{2}\s*/\s*(\d{1,2}):(\d{2})", body)
    if matched:
        duration = int(matched.group(1)) * 60 + int(matched.group(2))
    if duration <= 0:
        # 播放器没渲染出时间文本时，用 video 元素的时长兜底
        try:
            duration = int(info.get("duration_prop") or 0)
        except (TypeError, ValueError):
            duration = 0

    publish_time = None
    matched = re.search(r"发布时间：(\d{4}-\d{2}-\d{2} \d{2}:\d{2})", body)
    if matched:
        try:
            publish_time = datetime.strptime(matched.group(1), "%Y-%m-%d %H:%M")
        except ValueError:
            publish_time = None

    # 正文里「发布时间：」上方依次是标题和 点赞 / 评论 / 收藏 / 分享 四个数字（中间夹着「举报」）
    # 不按标题定位是因为正文里的标题会去掉 emoji，和 document.title 不完全一致
    digg_count = comment_count = collect_count = share_count = 0
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    numbers: list[str] = []
    for idx, line in enumerate(lines):
        if line.startswith("发布时间："):
            for prev in reversed(lines[:idx]):
                if prev == "举报":
                    continue
                if re.fullmatch(r"\d+(?:\.\d+)?万?", prev):
                    numbers.insert(0, prev)
                    if len(numbers) == 4:
                        break
                else:
                    break
            break
    if numbers:
        digg_count = _to_count(numbers[0])
        comment_count = _to_count(numbers[1]) if len(numbers) > 1 else 0
        collect_count = _to_count(numbers[2]) if len(numbers) > 2 else 0
        share_count = _to_count(numbers[3]) if len(numbers) > 3 else 0

    return {
        "aweme_id": aweme_id,
        "desc": desc,
        "author_name": author_name,
        "author_avatar": info.get("avatar") or None,
        "cover_url": cover_url,
        "iframe_url": iframe_url,
        "duration": duration,
        "digg_count": digg_count,
        "comment_count": comment_count,
        "collect_count": collect_count,
        "share_count": share_count,
        "publish_time": publish_time,
    }


def fetch_video_detail(aweme_id: str, cookie: str = "", storage_state: str | None = None) -> dict:
    """用浏览器打开视频页，提取预览所需信息。"""
    with sync_playwright() as playwright:
        browser = launch_browser(playwright)
        context = new_browser_context(browser, cookie=cookie, storage_state=storage_state)
        page = context.new_page()
        try:
            page.goto(
                _VIDEO_PAGE.format(aweme_id=aweme_id),
                wait_until="domcontentloaded",
                timeout=30000,
            )
            # 轮询等待详情渲染完成，比固定等待更快，也能及时识别验证码页
            deadline = time.time() + 12
            state = ""
            while time.time() < deadline:
                state = page.evaluate(_READY_SCRIPT) or ""
                if state in ("ready", "captcha"):
                    break
                page.wait_for_timeout(500)
            if state == "captcha":
                return {}
            # 详情出现后再稍等统计数字和播放器渲染稳定
            page.wait_for_timeout(800)
            info = page.evaluate(_EXTRACT_SCRIPT)
        finally:
            context.close()
            browser.close()
    return _parse_page_info(aweme_id, info)
