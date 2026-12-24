import base64
import json
import random
import time
from urllib.parse import urlencode

import httpx

from app.core.config import settings
from app.crawler import endpoints, mock
from app.crawler.signer import BrowserSigner, sign_via_service

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# 尽量贴近真实浏览器发出的请求头，避免因缺少常规头被识别为脚本
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "sec-ch-ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-site",
    "Origin": "https://www.douyin.com",
    "Priority": "u=1, i",
    "Referer": endpoints.REFERER,
}


def _extract_storage_tokens(storage_state: str | None) -> tuple[str | None, str | None]:
    """从 Playwright storage_state 里取 localStorage 中的 msToken 和 webid。"""
    if not storage_state:
        return None, None
    try:
        state = json.loads(storage_state)
    except ValueError:
        return None, None
    ms_token = None
    web_id = None
    for origin in state.get("origins") or []:
        for item in origin.get("localStorage") or []:
            name = item.get("name")
            value = item.get("value")
            if name == "msToken" and value:
                ms_token = value
            elif name in ("webid", "webId", "WEBID") and value:
                web_id = value
    return ms_token, web_id

# 抖音 Web 接口的通用参数，缺少时容易被风控
COMMON_PARAMS = {
    "device_platform": "webapp",
    "aid": "6383",
    "channel": "channel_pc_web",
    "pc_client_type": "1",
    "version_code": "190600",
    "version_name": "19.6.0",
    "cookie_enabled": "true",
    "platform": "PC",
    "downlink": "10",
    "effective_type": "4g",
    "round_trip_time": "50",
}


class CrawlError(RuntimeError):
    """采集失败的通用异常。"""


class RiskControlError(CrawlError):
    """命中风控，需要换账号或降级通道。"""


class SlideVerifyError(RiskControlError):
    """接口下发滑块验证挑战（bdturing），需要等待风控解除或更换网络。"""


def _bdturing_hint(response: httpx.Response) -> str | None:
    """解析响应头里的 x-vc-bdturing-parameters，返回验证类型描述；没有该头返回 None。"""
    raw = response.headers.get("x-vc-bdturing-parameters")
    if not raw:
        return None
    try:
        padded = raw + "=" * (-len(raw) % 4)
        payload = json.loads(base64.b64decode(padded).decode("utf-8"))
        vtype = payload.get("type") or ""
        subtype = payload.get("subtype") or ""
        if vtype or subtype:
            return f"type={vtype}, subtype={subtype}"
    except Exception:
        pass
    return "bdturing"


class DouyinClient:
    """接口直采通道。

    任何异常都向上抛出，由调用方决定重试、换账号还是降级到浏览器通道。
    """

    def __init__(
        self, cookie: str = "", storage_state: str | None = None, proxy: str | None = None
    ) -> None:
        self.cookie = cookie
        self.storage_state = storage_state
        self.proxy = proxy
        self._last_request_at = 0.0
        self._http: httpx.Client | None = None
        # 每个 client 持有自己的签名页面，便于多账号并发（Playwright 不能跨线程共享）
        self._signer: BrowserSigner | None = None
        # 从登录态里取 msToken / webid，带上它们更接近真实网页请求
        self.ms_token, self.web_id = _extract_storage_tokens(storage_state)

    def _session_params(self) -> dict:
        extra = {}
        if self.ms_token:
            extra["msToken"] = self.ms_token
        if self.web_id:
            extra["webid"] = self.web_id
        return extra

    def fetch_video_detail(self, aweme_id: str) -> dict:
        """获取作品详情（标题、作者、封面、时长、统计等），用于任务详情页预览。"""
        if settings.crawl_mock:
            return {}
        params = {
            **COMMON_PARAMS,
            **self._session_params(),
            "aweme_id": aweme_id,
        }
        return self._request(
            endpoints.VIDEO_DETAIL, params, referer=f"https://www.douyin.com/video/{aweme_id}"
        )

    def fetch_comments(self, aweme_id: str, cursor: int = 0, count: int = 20) -> dict:
        if settings.crawl_mock:
            return mock.comment_page(aweme_id, cursor, count)
        params = {
            **COMMON_PARAMS,
            **self._session_params(),
            "aweme_id": aweme_id,
            "cursor": cursor,
            "count": count,
            "item_type": 0,
        }
        return self._request(
            endpoints.COMMENT_LIST, params, referer=f"https://www.douyin.com/video/{aweme_id}"
        )

    def fetch_replies(
        self, aweme_id: str, comment_id: str, cursor: int = 0, count: int = 20
    ) -> dict:
        if settings.crawl_mock:
            return mock.comment_page(aweme_id, cursor, count, parent_id=comment_id)
        params = {
            **COMMON_PARAMS,
            **self._session_params(),
            "item_id": aweme_id,
            "comment_id": comment_id,
            "cursor": cursor,
            "count": count,
            "item_type": 0,
        }
        return self._request(
            endpoints.COMMENT_REPLY,
            params,
            referer=f"https://www.douyin.com/video/{aweme_id}",
            # 回复接口风控更严，使用更慢的请求节奏
            throttle_base=settings.crawl_reply_interval_seconds,
        )

    def close(self) -> None:
        self.close_signer()
        if self._http is not None:
            self._http.close()
            self._http = None

    def close_signer(self) -> None:
        """关闭签名页面；降级到浏览器通道前调用，避免 Playwright 实例冲突。"""
        if self._signer is not None:
            self._signer.close()
            self._signer = None

    def _sign(self, url: str) -> dict[str, str]:
        if settings.sign_service_url:
            return sign_via_service(url)
        if self._signer is None:
            self._signer = BrowserSigner(cookie=self.cookie, storage_state=self.storage_state)
        return {"X-Bogus": self._signer.sign(url)}

    def _request(
        self,
        url: str,
        params: dict,
        referer: str | None = None,
        throttle_base: float | None = None,
    ) -> dict:
        signed_params = {key: str(value) for key, value in params.items()}
        # 签名基于完整 URL（参数顺序与 httpx 发送顺序保持一致）
        sign_url = f"{url}?{urlencode(signed_params)}"
        signed_params.update(self._sign(sign_url))
        self._throttle(throttle_base)

        headers = dict(DEFAULT_HEADERS)
        if referer:
            headers["Referer"] = referer
        if self.cookie:
            headers["Cookie"] = self.cookie

        last_error: Exception | None = None
        for attempt in range(1, settings.crawl_max_retries + 1):
            try:
                response = self._get_http().get(url, params=signed_params, headers=headers)
            except httpx.HTTPError as exc:
                last_error = CrawlError(f"请求失败：{exc}")
                self._backoff(attempt)
                continue

            if response.status_code in (403, 429):
                raise RiskControlError(f"命中风控，HTTP {response.status_code}")
            if response.status_code >= 400:
                last_error = CrawlError(f"HTTP {response.status_code}")
                self._backoff(attempt)
                continue

            # 空响应或非 JSON 时检查是否下发了滑块验证挑战（bdturing）
            if not response.text.strip():
                hint = _bdturing_hint(response)
                if hint is not None:
                    raise SlideVerifyError(f"触发滑块验证（{hint}），需等待风控解除或更换网络")
                raise RiskControlError("接口返回空响应，疑似被风控拦截")

            try:
                data = response.json()
            except ValueError as exc:
                hint = _bdturing_hint(response)
                if hint is not None:
                    raise SlideVerifyError(
                        f"触发滑块验证（{hint}），需等待风控解除或更换网络"
                    ) from exc
                raise RiskControlError("响应不是合法 JSON，疑似被风控拦截") from exc

            if not isinstance(data, dict):
                raise RiskControlError("响应结构异常，疑似被风控拦截")

            status_code = data.get("status_code")
            if status_code not in (0, None):
                raise RiskControlError(f"接口返回 status_code={status_code}：{data.get('status_msg')}")
            return data

        raise last_error or CrawlError("采集失败，原因未知")

    def _get_http(self) -> httpx.Client:
        if self._http is None:
            self._http = httpx.Client(timeout=20.0, proxy=self.proxy, follow_redirects=True)
        return self._http

    def _throttle(self, base_seconds: float | None = None) -> None:
        """两次请求之间随机等待，偶尔模拟真人停顿，避免固定节奏被识别为脚本。"""
        base = settings.crawl_interval_seconds if base_seconds is None else base_seconds
        elapsed = time.monotonic() - self._last_request_at
        interval = random.uniform(base * 0.6, base * 1.8)
        # 约 8% 概率插入一次较长停顿，模拟真人刷评论时停下来看内容
        if random.random() < 0.08:
            interval += random.uniform(2.0, 5.0)
        wait = interval - elapsed
        if wait > 0:
            time.sleep(wait)
        self._last_request_at = time.monotonic()

    @staticmethod
    def _backoff(attempt: int) -> None:
        time.sleep(min(2 ** attempt, 8) + random.uniform(0, 1.5))
