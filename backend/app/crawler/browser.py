"""浏览器通道：带登录态打开作品页，拦截评论接口响应。

为了降低被识别为自动化的概率，这里做了几件事：
- 移除 navigator.webdriver 等自动化特征
- 使用真实 UA、中文语言环境、随机视口
- 滚动、鼠标移动、等待间隔都带随机性
- 命中安全验证时主动抛错，交由上层换账号或稍后重试
"""

import json
import random
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright

from app.core.config import settings
from app.crawler import endpoints
from app.crawler.client import USER_AGENT
from app.crawler.humanize import human_mouse_move, human_scroll, random_delay

_STEALTH_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN', 'zh']});
Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
window.chrome = window.chrome || {runtime: {}};
"""

_VIEWPORTS = [
    {"width": 1366, "height": 768},
    {"width": 1440, "height": 900},
    {"width": 1536, "height": 864},
]

_LAUNCH_ARGS = ["--disable-blink-features=AutomationControlled", "--disable-infobars"]


class BrowserChannelError(RuntimeError):
    """浏览器通道失败。"""


class RiskControlError(BrowserChannelError):
    """页面出现安全验证或风控拦截。"""


def launch_browser(playwright, headless: bool | None = None, interactive: bool = False):
    """启动浏览器。

    默认优先复用系统 Chrome；interactive=True（手动滑块验证/登录等需要用户
    操作的窗口）必须用 Playwright 自带 Chromium：部分系统 Chrome 版本里
    跨域验证 iframe 收不到鼠标事件，滑块拖不动。
    """
    is_headless = settings.browser_headless if headless is None else headless
    if interactive:
        return playwright.chromium.launch(headless=is_headless, args=_LAUNCH_ARGS)
    try:
        return playwright.chromium.launch(
            channel="chrome", headless=is_headless, args=_LAUNCH_ARGS
        )
    except Exception:
        return playwright.chromium.launch(headless=is_headless, args=_LAUNCH_ARGS)


def _parse_cookie_string(cookie: str) -> list[dict]:
    cookies = []
    for part in cookie.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        cookies.append(
            {"name": name.strip(), "value": value.strip(), "domain": ".douyin.com", "path": "/"}
        )
    return cookies


def new_browser_context(browser, cookie: str | None = None, storage_state: str | None = None):
    """创建带反检测脚本与登录态的浏览器上下文。"""
    options: dict = {
        "user_agent": USER_AGENT,
        "viewport": random.choice(_VIEWPORTS),
        "locale": "zh-CN",
        "timezone_id": "Asia/Shanghai",
    }
    if storage_state:
        try:
            options["storage_state"] = json.loads(storage_state)
        except ValueError:
            pass

    context = browser.new_context(**options)
    context.add_init_script(_STEALTH_SCRIPT)
    # storage_state 里已包含 Cookie 时不再重复注入
    if cookie and not storage_state:
        parsed = _parse_cookie_string(cookie)
        if parsed:
            context.add_cookies(parsed)
    return context


def _has_captcha(page) -> bool:
    url = page.url.lower()
    if "verify" in url or "captcha" in url:
        return True
    try:
        return (
            page.locator("#captcha_container, .captcha_verify_container, .verify-bar").count() > 0
        )
    except Exception:
        return False


def _count_comments(pages: list[dict]) -> int:
    """统计已拦截响应里的评论总数，仅用于进度回调。"""
    total = 0
    for item in pages:
        if isinstance(item, dict):
            total += len(item.get("comments") or [])
    return total


def fetch_comment_page(
    aweme_id: str,
    cursor: int = 0,
    count: int = 20,
    cookie: str | None = None,
    storage_state: str | None = None,
    max_pages: int = 1,
    on_page=None,
) -> dict:
    """打开作品页拦截评论接口响应，滚动加载一级评论并展开二级回复后合并返回。"""
    pages: list[dict] = []
    replies: list[dict] = []

    with sync_playwright() as playwright:
        browser = launch_browser(playwright)
        context = new_browser_context(browser, cookie=cookie, storage_state=storage_state)
        page = context.new_page()

        def handle_response(response) -> None:
            url = response.url
            if "comment/list" not in url:
                return
            try:
                data = response.json()
            except Exception:
                return
            # 只接收评论列表结构的 dict，忽略同 URL 片段返回的数组或错误响应
            if not isinstance(data, dict) or "comments" not in data:
                return
            if "comment/list/reply" in url:
                query = parse_qs(urlparse(url).query)
                url_parent_id = (query.get("comment_id") or [""])[0]
                for item in data.get("comments") or []:
                    if not isinstance(item, dict):
                        continue
                    parent_id = str(item.get("reply_id") or url_parent_id or "")
                    replies.append({"parent_id": parent_id or url_parent_id, "comment": item})
                return
            pages.append(data)

        def reply_count() -> int:
            return len(replies)

        def expand_replies(budget: int) -> int:
            """反复点击「展开 N 条回复」按钮，把折叠的二级回复全部加载出来。"""
            clicks = 0
            stale = 0
            while clicks < budget:
                buttons = page.locator("button.comment-reply-expand-btn", has_text="展开")
                if buttons.count() == 0:
                    break
                target = buttons.first
                try:
                    target.scroll_into_view_if_needed(timeout=1500)
                    target.click(timeout=2000)
                except Exception:
                    stale += 1
                    if stale >= 3:
                        break
                    continue
                before = reply_count()
                clicks += 1
                # 等新的回复响应到达，最多约 1.6 秒
                for _ in range(8):
                    page.wait_for_timeout(200)
                    if reply_count() > before:
                        break
                if reply_count() == before:
                    stale += 1
                    if stale >= 3:
                        break
                else:
                    stale = 0
            return clicks

        page.on("response", handle_response)
        try:
            page.goto(
                endpoints.VIDEO_PAGE.format(aweme_id=aweme_id),
                wait_until="domcontentloaded",
                timeout=30000,
            )
            random_delay(1.2, 2.6)
            viewport = page.viewport_size or _VIEWPORTS[0]
            human_mouse_move(page, viewport["width"], viewport["height"])

            if _has_captcha(page):
                raise RiskControlError("打开作品页触发安全验证")

            # 等首屏评论接口返回
            for _ in range(10):
                if pages:
                    break
                page.wait_for_timeout(1000)
            if pages and on_page is not None:
                on_page(len(pages), _count_comments(pages))

            # 首屏评论的折叠回复也展开
            click_budget = max(0, settings.browser_reply_click_limit)
            click_budget -= expand_replies(click_budget)

            # 滚动加载后续页
            empty_rounds = 0
            for _ in range(max(0, max_pages - 1)):
                if not pages or not pages[-1].get("has_more"):
                    break
                before = len(pages)
                # 评论区在视频页右侧，先把鼠标移到评论区再滚动
                page.mouse.move(
                    int(viewport["width"] * random.uniform(0.72, 0.86)),
                    int(viewport["height"] * random.uniform(0.45, 0.65)),
                )
                human_scroll(page, distance=random.randint(480, 880), steps=random.randint(3, 6))
                random_delay(0.5, 1.2)
                for _ in range(4):
                    if len(pages) > before:
                        break
                    page.wait_for_timeout(700)
                if _has_captcha(page):
                    raise RiskControlError("滚动加载评论时触发安全验证")
                if len(pages) > before:
                    empty_rounds = 0
                    if on_page is not None:
                        on_page(len(pages), _count_comments(pages))
                    # 新加载的一级评论里若有折叠回复，顺手展开
                    if click_budget > 0:
                        click_budget -= expand_replies(click_budget)
                else:
                    empty_rounds += 1
                    # 连续两轮滚动没有触发新的评论请求，说明已加载完或页面结构变化
                    if empty_rounds >= 2:
                        break
        finally:
            context.close()
            browser.close()

    if not pages:
        raise BrowserChannelError("浏览器通道未捕获到评论响应，可能需要登录或已触发风控")

    comments = []
    seen: set[str] = set()
    for item in pages:
        if not isinstance(item, dict):
            continue
        for comment in item.get("comments") or []:
            cid = str(comment.get("cid") or "")
            if cid and cid not in seen:
                seen.add(cid)
                comments.append(comment)

    unique_replies = []
    seen_replies: set[str] = set()
    for entry in replies:
        comment = entry["comment"]
        cid = str(comment.get("cid") or "")
        if cid and cid not in seen_replies:
            seen_replies.add(cid)
            unique_replies.append(entry)

    return {
        "comments": comments,
        "replies": unique_replies,
        "has_more": False,
        "cursor": len(comments),
    }
