"""扫码登录：打开抖音首页截取二维码，轮询 Cookie 判断登录是否完成。

会话只存在内存里，适合单进程 API 服务；登录成功后把 Cookie 与
Playwright storage_state 一起写入 accounts 表。
"""

import base64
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

# 登录过程写文件日志，便于排查扫码后未保存的问题
_LOG_DIR = Path(__file__).resolve().parents[2] / "logs"
_LOG_DIR.mkdir(parents=True, exist_ok=True)
logger = logging.getLogger("login")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    _handler = logging.FileHandler(_LOG_DIR / "login.log", encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(_handler)
    logger.propagate = False

LOGIN_URL = "https://www.douyin.com/"
QR_SELECTOR = "#douyin_login_comp_scan_code_qrcode"
_LOGIN_COOKIE_NAMES = ("sessionid", "sessionid_ss")
_CONFIRM_KEYWORDS = ("已扫码", "请在手机上确认", "请在手机端确认", "扫码成功")
_EXPIRED_KEYWORDS = ("二维码已失效", "二维码已过期", "已失效", "点击刷新")
_CAPTCHA_KEYWORDS = ("安全验证", "拖动滑块", "完成验证", "身份验证")
_CLICK_LOGIN_SCRIPT = """
(() => {
  const button = Array.from(document.querySelectorAll('button')).find(
    (item) => (item.innerText || '').trim() === '登录'
  );
  if (button) button.click();
})();
"""
_REFRESH_QR_SCRIPT = """
(() => {
  const target = Array.from(document.querySelectorAll('button, div, span, a')).find((el) => {
    const text = (el.innerText || '').trim();
    return text === '点击刷新' || text === '刷新' || text === '重新获取';
  });
  if (target) { target.click(); return true; }
  return false;
})();
"""


@dataclass
class LoginSession:
    id: str
    status: str = "pending"
    message: str = "正在打开抖音登录页..."
    qr_image: str | None = None
    account_id: int | None = None
    created_at: float = field(default_factory=time.time)
    cancel_event: threading.Event = field(default_factory=threading.Event)


_sessions: dict[str, LoginSession] = {}
_lock = threading.Lock()


def start_login_session() -> LoginSession:
    """创建扫码会话并在后台线程里跑浏览器。"""
    session = LoginSession(id=uuid.uuid4().hex)
    with _lock:
        _cleanup_expired()
        # 同一时间只保留一个扫码会话，避免多个浏览器实例同时运行
        for other in _sessions.values():
            if other.status == "pending":
                other.cancel_event.set()
        _sessions[session.id] = session
    threading.Thread(
        target=_run_login, args=(session,), name=f"qr-login-{session.id[:8]}", daemon=True
    ).start()
    return session


def get_login_session(session_id: str) -> LoginSession | None:
    with _lock:
        return _sessions.get(session_id)


def cancel_login_session(session_id: str) -> bool:
    session = get_login_session(session_id)
    if session is None:
        return False
    session.cancel_event.set()
    if session.status == "pending":
        session.status = "cancelled"
        session.message = "已取消登录"
    return True


def _cleanup_expired() -> None:
    now = time.time()
    stale = [
        key
        for key, item in _sessions.items()
        if now - item.created_at > settings.login_session_ttl * 3
    ]
    for key in stale:
        _sessions.pop(key, None)


def _save_account(
    cookie: str, storage_state: dict, ttwid: str | None, ms_token: str | None
) -> int:
    db = SessionLocal()
    try:
        account = Account(
            nickname=f"抖音账号 {time.strftime('%m-%d %H:%M')}",
            cookie=cookie,
            storage_state=json.dumps(storage_state, ensure_ascii=False),
            ttwid=ttwid,
            ms_token=ms_token,
            status="active",
        )
        db.add(account)
        db.commit()
        db.refresh(account)
        return account.id
    finally:
        db.close()


def _run_login(session: LoginSession) -> None:
    sid = session.id[:8]
    logger.info("session %s start", sid)
    try:
        with sync_playwright() as playwright:
            browser = launch_browser(
                playwright, headless=settings.login_browser_headless, interactive=True
            )
            context = new_browser_context(browser)
            page = context.new_page()
            try:
                page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=40000)
                page.wait_for_timeout(2500)

                qr = page.locator(QR_SELECTOR)
                try:
                    # 有时首页会自动弹出登录面板，否则点右上角「登录」
                    qr.wait_for(state="visible", timeout=3000)
                except Exception:
                    page.evaluate(_CLICK_LOGIN_SCRIPT)

                qr.wait_for(state="visible", timeout=15000)
                # 等二维码图片真正加载完成，避免截到占位图
                for _ in range(10):
                    loaded = qr.evaluate(
                        "el => { const img = el.querySelector('img'); "
                        "return !!(img && img.complete && img.naturalWidth >= 100); }"
                    )
                    if loaded:
                        break
                    page.wait_for_timeout(400)
                png = qr.screenshot()
                session.qr_image = "data:image/png;base64," + base64.b64encode(png).decode()
                session.message = "请用抖音 App 扫码，并在手机上确认登录"
                logger.info("session %s qr ready", sid)

                last_qr_src = qr.evaluate(
                    "el => { const img = el.querySelector('img'); return img ? img.src : ''; }"
                )

                last_state = ""
                last_auth: tuple[str, ...] = ()
                deadline = time.time() + settings.login_session_ttl
                while time.time() < deadline and not session.cancel_event.is_set():
                    cookies = context.cookies()
                    auth_names = tuple(
                        sorted(
                            item["name"]
                            for item in cookies
                            if item["name"] in _LOGIN_COOKIE_NAMES and item.get("value")
                        )
                    )
                    if auth_names and auth_names != last_auth:
                        last_auth = auth_names
                        logger.info("session %s auth cookies=%s", sid, list(auth_names))
                    if auth_names:
                        page.wait_for_timeout(1500)
                        cookies = context.cookies()
                        storage = context.storage_state()
                        cookie_text = "; ".join(
                            f"{item['name']}={item['value']}" for item in cookies
                        )
                        ttwid = next(
                            (item["value"] for item in cookies if item["name"] == "ttwid"), None
                        )
                        ms_token = next(
                            (item["value"] for item in cookies if item["name"] == "msToken"), None
                        )
                        try:
                            session.account_id = _save_account(
                                cookie_text, storage, ttwid, ms_token
                            )
                        except Exception:
                            logger.exception("session %s save account failed", sid)
                            raise
                        session.status = "success"
                        session.message = "登录成功，账号已加入账号池"
                        logger.info("session %s success account_id=%s", sid, session.account_id)
                        break

                    # 检测页面状态：已扫码待确认 / 二维码失效 / 安全验证
                    try:
                        page_text = page.evaluate(
                            "() => (document.body ? document.body.innerText : '')"
                        ) or ""
                        state = "pending"
                        if any(word in page_text for word in _CAPTCHA_KEYWORDS):
                            state = "captcha"
                            session.message = "检测到安全验证，请在打开的 Chrome 窗口中完成验证"
                        elif any(word in page_text for word in _CONFIRM_KEYWORDS):
                            state = "scanned"
                            session.message = "已扫码，请在手机上确认登录"
                        elif any(word in page_text for word in _EXPIRED_KEYWORDS):
                            state = "expired"
                            if page.evaluate(_REFRESH_QR_SCRIPT):
                                page.wait_for_timeout(1200)
                                session.message = "二维码已刷新，请重新扫码"
                            else:
                                session.message = "二维码已失效，请点击「重新获取二维码」"
                        if state != last_state:
                            last_state = state
                            extra = f" text={page_text[:160]!r}" if state == "captcha" else ""
                            logger.info("session %s page state=%s%s", sid, state, extra)
                        # 二维码图片变化（页面自动刷新）时同步更新给前端
                        current_src = qr.evaluate(
                            "el => { const img = el.querySelector('img'); return img ? img.src : ''; }"
                        )
                        if current_src and current_src != last_qr_src:
                            last_qr_src = current_src
                            page.wait_for_timeout(600)
                            png = qr.screenshot()
                            session.qr_image = (
                                "data:image/png;base64," + base64.b64encode(png).decode()
                            )
                            logger.info("session %s qr refreshed", sid)
                    except Exception:
                        pass

                    page.wait_for_timeout(1500)

                if session.status == "pending":
                    if session.cancel_event.is_set():
                        session.status = "cancelled"
                        session.message = "已取消登录"
                        logger.info("session %s cancelled", sid)
                    else:
                        session.status = "expired"
                        session.message = "二维码已过期，请重新获取"
                        logger.info("session %s expired", sid)
            finally:
                context.close()
                browser.close()
    except Exception as exc:
        if session.status == "pending":
            session.status = "failed"
            # 只保留首行并截断，避免把 SQL 参数等长内容直接展示到前端
            detail = str(exc).splitlines()[0][:120] if str(exc) else exc.__class__.__name__
            session.message = f"扫码登录失败：{detail}"
            logger.exception("session %s failed: %s", sid, detail)
