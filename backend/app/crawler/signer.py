"""接口签名：生成抖音评论接口所需的 X-Bogus。

优先调用独立签名服务（SIGN_SERVICE_URL）；未配置时在本地启动一个
Playwright 页面，调用抖音页面里的 webmssdk（frontierSign）生成签名。

每个采集线程持有自己的 BrowserSigner（Playwright sync API 不能跨线程使用），
这样多账号并发时每个账号有独立的签名页面。
"""

from urllib.parse import parse_qs, urlparse

import httpx

from app.core.config import settings


class SignatureError(RuntimeError):
    """签名不可用，调用方应降级到浏览器通道。"""


def sign_via_service(url: str) -> dict[str, str]:
    query = {key: values[0] for key, values in parse_qs(urlparse(url).query).items()}
    payload = {"url": url, **query}
    try:
        with httpx.Client(timeout=5.0) as client:
            response = client.post(settings.sign_service_url, json=payload)
            response.raise_for_status()
            data = response.json()
    except httpx.HTTPError as exc:
        raise SignatureError(f"签名服务调用失败：{exc}") from exc

    x_bogus = data.get("X-Bogus") or data.get("x_bogus") or data.get("a_bogus")
    if not x_bogus:
        raise SignatureError("签名服务未返回 X-Bogus")
    return {"X-Bogus": str(x_bogus)}


class BrowserSigner:
    """一个已登录的抖音页面，用页面内的 webmssdk 生成签名。"""

    def __init__(self, cookie: str = "", storage_state: str | None = None) -> None:
        self.cookie = cookie
        self.storage_state = storage_state
        self._playwright = None
        self._browser = None
        self._context = None
        self._page = None
        self._start()

    def _start(self) -> None:
        # 延迟导入，避免与 client/browser 模块循环依赖
        from playwright.sync_api import sync_playwright

        from app.crawler.browser import launch_browser, new_browser_context

        self._playwright = sync_playwright().start()
        self._browser = launch_browser(self._playwright)
        self._context = new_browser_context(
            self._browser, cookie=self.cookie, storage_state=self.storage_state
        )
        self._page = self._context.new_page()
        self._page.goto("https://www.douyin.com/", wait_until="domcontentloaded", timeout=40000)
        for _ in range(30):
            if self._page.evaluate(
                "() => !!(window.byted_acrawler && window.byted_acrawler.frontierSign)"
            ):
                return
            self._page.wait_for_timeout(500)
        raise SignatureError("抖音页面未加载出签名函数 frontierSign")

    def sign(self, url: str) -> str:
        if self._page is None:
            raise SignatureError("签名页面未就绪")
        result = self._page.evaluate(
            """(u) => {
            try { return window.byted_acrawler.frontierSign({url: u}); }
            catch (e) { return {error: String(e)}; }
        }""",
            url,
        )
        if not isinstance(result, dict) or not result.get("X-Bogus"):
            raise SignatureError(f"签名生成失败：{result}")
        return str(result["X-Bogus"])

    def close(self) -> None:
        for item in (self._context, self._browser, self._playwright):
            try:
                if item is None:
                    continue
                if hasattr(item, "close"):
                    item.close()
                elif hasattr(item, "stop"):
                    item.stop()
            except Exception:
                pass
        self._context = None
        self._browser = None
        self._playwright = None
        self._page = None
