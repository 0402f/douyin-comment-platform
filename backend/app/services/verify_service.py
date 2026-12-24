"""手动风控验证：命中滑块验证时弹出有头浏览器，由用户手动完成后写回登录态。

会话只存在内存里，适合单进程 API 服务；worker 命中滑块时直接调用
`start_verify_session`，也可由账号池页面手动点击「重新验证」触发。
"""

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field

from playwright.sync_api import sync_playwright

from app.core.config import settings
from app.core.database import SessionLocal
from app.crawler.browser import launch_browser, new_browser_context
from app.models.account import Account
from app.models.task import Task, TaskStatus

logger = logging.getLogger(__name__)

# 验证页上常见的滑块/安全验证特征
_CAPTCHA_SELECTORS = (
    "#captcha_container",
    ".captcha_verify_container",
    ".verify-bar",
    "#captcha-verify-image",
    ".captcha_verify_slide",
)
_CAPTCHA_KEYWORDS = ("拖动滑块", "完成验证", "安全验证", "请按住滑块")
_VIDEO_PAGE = "https://www.douyin.com/video/{aweme_id}"


@dataclass
class VerifySession:
    id: str
    account_id: int
    aweme_id: str | None = None
    status: str = "verifying"
    message: str = "已弹出浏览器窗口，请手动完成滑块/安全验证"
    created_at: float = field(default_factory=time.time)
    cancel_event: threading.Event = field(default_factory=threading.Event)


_sessions: dict[str, VerifySession] = {}
# 每个账号同时只保留一个验证会话
_account_sessions: dict[int, str] = {}
_lock = threading.Lock()


def start_verify_session(account_id: int, aweme_id: str | None = None) -> VerifySession:
    """为指定账号启动手动验证会话（已在进行中则复用）。"""
    with _lock:
        existing_id = _account_sessions.get(account_id)
        if existing_id:
            existing = _sessions.get(existing_id)
            if existing is not None and existing.status == "verifying":
                return existing

        db = SessionLocal()
        try:
            account = db.get(Account, account_id)
            if account is None:
                raise ValueError("账号不存在")
            cookie = account.cookie or ""
            storage_state = account.storage_state
            account.status = "verifying"
            db.commit()
        finally:
            db.close()

    session = VerifySession(id=uuid.uuid4().hex, account_id=account_id, aweme_id=aweme_id)
    with _lock:
        _sessions[session.id] = session
        _account_sessions[account_id] = session.id

    # 需要人工操作浏览器验证码，强制有头运行
    threading.Thread(
        target=_run_verify,
        args=(session, cookie, storage_state),
        name=f"verify-{session.id[:8]}",
        daemon=True,
    ).start()
    return session


def get_verify_session(session_id: str) -> VerifySession | None:
    with _lock:
        return _sessions.get(session_id)


def get_account_verify_session(account_id: int) -> VerifySession | None:
    with _lock:
        session_id = _account_sessions.get(account_id)
        if not session_id:
            return None
        return _sessions.get(session_id)


def cancel_verify_session(session_id: str) -> bool:
    session = get_verify_session(session_id)
    if session is None:
        return False
    session.cancel_event.set()
    return True


def _detect_captcha(page) -> bool:
    """检查当前页面是否仍停留在安全验证/滑块页面。"""
    try:
        url = page.url.lower()
        if "verify" in url or "captcha" in url:
            return True
        for selector in _CAPTCHA_SELECTORS:
            if page.locator(selector).count() > 0:
                return True
        body = page.evaluate("() => (document.body ? document.body.innerText : '')") or ""
        return any(word in body for word in _CAPTCHA_KEYWORDS)
    except Exception:
        return False


def _read_cookies(context) -> tuple[str, str | None, str | None]:
    cookies = context.cookies()
    cookie_text = "; ".join(f"{item['name']}={item['value']}" for item in cookies)
    ttwid = next((item["value"] for item in cookies if item["name"] == "ttwid"), None)
    ms_token = next((item["value"] for item in cookies if item["name"] == "msToken"), None)
    return cookie_text, ttwid, ms_token


def _freeze_account(account_id: int) -> None:
    db = SessionLocal()
    try:
        account = db.get(Account, account_id)
        if account is not None and account.status == "verifying":
            account.status = "frozen"
            db.commit()
    finally:
        db.close()


def _release_pending_tasks(status: str, message: str) -> None:
    """验证未完成时，把等待验证的任务切到暂停态，避免无限弹窗。"""
    db = SessionLocal()
    try:
        tasks = db.query(Task).filter(Task.status == TaskStatus.VERIFYING.value).all()
        for task in tasks:
            task.status = status
            task.error = message[:500]
            task.cooldown_until = None
            task.cooldown_kind = None
        db.commit()
    finally:
        db.close()


def _write_back(account_id: int, cookie_text: str, storage: dict, ttwid, ms_token) -> None:
    """把验证通过后的新登录态写回账号，并解冻账号、恢复等待验证的任务。"""
    db = SessionLocal()
    try:
        account = db.get(Account, account_id)
        if account is not None:
            account.cookie = cookie_text
            account.storage_state = json.dumps(storage, ensure_ascii=False)
            if ttwid:
                account.ttwid = ttwid
            if ms_token:
                account.ms_token = ms_token
            account.status = "active"
            account.risk_level = 0
        # 恢复所有因等待验证而挂起的任务
        tasks = db.query(Task).filter(Task.status == TaskStatus.VERIFYING.value).all()
        for task in tasks:
            task.status = TaskStatus.RUNNING.value
            task.error = None
            task.cooldown_until = None
            task.cooldown_kind = None
            task.cooldown_count = 0
        db.commit()
    finally:
        db.close()


def _run_verify(session: VerifySession, cookie: str, storage_state: str | None) -> None:
    started = time.time()
    deadline = started + max(30, settings.crawl_verify_timeout)
    try:
        with sync_playwright() as playwright:
            browser = launch_browser(playwright, headless=False)
            context = new_browser_context(browser, cookie=cookie, storage_state=storage_state)
            page = context.new_page()
            try:
                target = (
                    _VIDEO_PAGE.format(aweme_id=session.aweme_id)
                    if session.aweme_id
                    else "https://www.douyin.com/"
                )
                page.goto(target, wait_until="domcontentloaded", timeout=40000)

                cleared_since: float | None = None
                while time.time() < deadline and not session.cancel_event.is_set():
                    page.wait_for_timeout(int(max(0.2, settings.crawl_verify_poll_seconds) * 1000))
                    if _detect_captcha(page):
                        cleared_since = None
                        continue
                    # 连续 2 次检测不到验证页才认为已通过
                    if cleared_since is None:
                        cleared_since = time.time()
                        continue
                    if time.time() - cleared_since < 2.0:
                        continue

                    cookie_text, ttwid, ms_token = _read_cookies(context)
                    new_storage = context.storage_state()
                    _write_back(session.account_id, cookie_text, new_storage, ttwid, ms_token)
                    session.status = "success"
                    session.message = "验证已完成，账号已恢复，任务继续采集"
                    logger.info("账号 %s 手动验证通过", session.account_id)
                    return

                if session.cancel_event.is_set():
                    session.status = "cancelled"
                    session.message = "已取消验证"
                    _freeze_account(session.account_id)
                    _release_pending_tasks(TaskStatus.PAUSED.value, "已取消手动验证，可在账号池重新验证后恢复任务")
                else:
                    session.status = "timeout"
                    session.message = "等待验证超时，请在账号池点击「去验证」"
                    _freeze_account(session.account_id)
                    _release_pending_tasks(TaskStatus.PAUSED.value, "等待手动验证超时，可在账号池重新验证后恢复任务")
            finally:
                try:
                    context.close()
                    browser.close()
                except Exception:
                    pass
    except Exception as exc:
        session.status = "failed"
        session.message = f"验证窗口启动失败：{str(exc).splitlines()[0][:120]}"
        logger.exception("账号 %s 手动验证异常", session.account_id)
        _freeze_account(session.account_id)
        _release_pending_tasks(TaskStatus.PAUSED.value, session.message)
