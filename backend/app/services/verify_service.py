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
from pathlib import Path

from playwright.sync_api import sync_playwright

from app.core.config import settings
from app.core.database import SessionLocal
from app.crawler.browser import launch_browser, new_browser_context
from app.models.account import Account
from app.models.task import Task, TaskShard, TaskStatus
from sqlalchemy import select

_LOG_DIR = Path(__file__).resolve().parents[2] / "logs"
_LOG_DIR.mkdir(parents=True, exist_ok=True)
logger = logging.getLogger("verify")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    _handler = logging.FileHandler(_LOG_DIR / "verify.log", encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(_handler)
    logger.propagate = False

# 验证页（滑块/拼图）的可见元素特征；页面自带隐藏的 rmc-nocaptcha iframe，必须判断可见性
_CAPTCHA_SELECTORS = (
    "#captcha_container",
    ".captcha_verify_container",
    ".verify-bar",
    ".captcha_verify_bar",
    "#captcha-verify-image",
    ".captcha_verify_slide",
    "#verify-bar",
)
_CAPTCHA_KEYWORDS = (
    "拖动滑块",
    "完成验证",
    "安全验证",
    "请按住滑块",
    "点击完成验证",
    "拖动完成",
    "拼图",
)
_DETECT_SCRIPT = """(sels) => {
    const visible = (el) => {
        const rect = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        return rect.width > 0 && rect.height > 0 && style.display !== 'none'
            && style.visibility !== 'hidden' && parseFloat(style.opacity || '1') > 0;
    };
    for (const sel of sels) {
        const nodes = document.querySelectorAll(sel);
        for (const node of nodes) {
            if (visible(node)) return sel;
        }
    }
    return '';
}"""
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
            if aweme_id is None:
                # 手动「去验证」时沿用最近任务的作品页，打开后才能触发回复滑块
                shard = db.scalars(
                    select(TaskShard)
                    .join(Task, Task.id == TaskShard.task_id)
                    .where(Task.status.in_(("running", "verifying", "paused")))
                    .order_by(TaskShard.id.desc())
                    .limit(1)
                ).first()
                if shard is not None:
                    aweme_id = shard.aweme_id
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


def _frame_captcha_text(frame) -> str:
    try:
        body = frame.evaluate("() => (document.body ? document.body.innerText : '')") or ""
    except Exception:
        return ""
    return body if any(word in body for word in _CAPTCHA_KEYWORDS) else ""


def _detect_captcha(page) -> bool:
    """检查页面或任意 iframe 中是否出现可见的滑块/拼图验证元素。"""
    try:
        frame = getattr(page, "main_frame", None) or page
        if frame.evaluate(_DETECT_SCRIPT, list(_CAPTCHA_SELECTORS)):
            return True
        if _frame_captcha_text(frame):
            return True
    except Exception:
        pass
    main_frame = getattr(page, "main_frame", None)
    for frame in getattr(page, "frames", []):
        if main_frame is not None and frame == main_frame:
            continue
        try:
            # 抖音页面常驻隐藏的 rmc-nocaptcha iframe，只有可见验证元素才算
            if frame.evaluate(_DETECT_SCRIPT, list(_CAPTCHA_SELECTORS)):
                return True
            if _frame_captcha_text(frame):
                return True
        except Exception:
            continue
    return False


def _trigger_captcha(page) -> None:
    """主动触发回复接口请求：展开评论区里的「展开回复」，让平台弹出滑块验证。"""
    try:
        page.mouse.move(900, 500)
        page.mouse.wheel(0, 900)
        page.wait_for_timeout(800)
    except Exception:
        pass
    try:
        buttons = page.locator("button.comment-reply-expand-btn", has_text="展开")
        total = buttons.count()
    except Exception:
        total = 0
    for index in range(min(total, 3)):
        try:
            button = buttons.nth(index)
            button.scroll_into_view_if_needed(timeout=1500)
            button.click(timeout=2000)
            page.wait_for_timeout(700)
        except Exception:
            continue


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
            browser = launch_browser(playwright, headless=False, interactive=True)
            context = new_browser_context(browser, cookie=cookie, storage_state=storage_state)
            page = context.new_page()
            try:
                target = (
                    _VIDEO_PAGE.format(aweme_id=session.aweme_id)
                    if session.aweme_id
                    else "https://www.douyin.com/"
                )
                logger.info("账号 %s 验证窗口打开：%s", session.account_id, target)
                page.goto(target, wait_until="domcontentloaded", timeout=40000)

                def any_captcha() -> bool:
                    for item in list(context.pages):
                        try:
                            if _detect_captcha(item):
                                return True
                        except Exception:
                            continue
                    return False

                # 只有真正出现过滑块、之后又消失，才算用户完成了验证；
                # 避免页面没触发验证时被误判为通过而反复弹窗
                seen_captcha = False
                cleared_since: float | None = None
                last_trigger = 0.0
                trigger_attempts = 0
                while time.time() < deadline and not session.cancel_event.is_set():
                    page.wait_for_timeout(int(max(0.2, settings.crawl_verify_poll_seconds) * 1000))
                    if any_captcha():
                        if not seen_captcha:
                            logger.info("账号 %s 验证页出现滑块", session.account_id)
                            session.message = "请在弹出的浏览器窗口中拖动滑块完成验证"
                        seen_captcha = True
                        cleared_since = None
                        continue

                    if not seen_captcha:
                        now = time.time()
                        if now - last_trigger >= 4.0 and trigger_attempts < 30:
                            last_trigger = now
                            trigger_attempts += 1
                            _trigger_captcha(page)
                            if trigger_attempts == 1:
                                session.message = "正在打开评论区触发安全验证，请稍候..."
                        continue

                    # 已出现过滑块：连续 2 秒检测不到验证页才认为已通过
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
                    logger.info("账号 %s 已取消验证", session.account_id)
                    _freeze_account(session.account_id)
                    _release_pending_tasks(TaskStatus.PAUSED.value, "已取消手动验证，可在账号池重新验证后恢复任务")
                elif not seen_captcha:
                    session.status = "timeout"
                    session.message = "未检测到滑块验证，账号保持冻结，请稍后重试或更换网络/账号"
                    logger.warning("账号 %s 验证超时：未出现滑块", session.account_id)
                    _freeze_account(session.account_id)
                    _release_pending_tasks(TaskStatus.PAUSED.value, "未触发滑块验证，可在账号池点击「去验证」重试")
                else:
                    session.status = "timeout"
                    session.message = "等待验证超时，请在账号池点击「去验证」"
                    logger.warning("账号 %s 验证超时：滑块未完成", session.account_id)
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
