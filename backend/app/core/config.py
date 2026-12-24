from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """全局配置，全部通过环境变量覆盖。"""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "抖音评论采集平台"
    api_prefix: str = "/api/v1"
    database_url: str = "mysql+pymysql://douyin:douyin@localhost:3306/douyin?charset=utf8mb4"
    redis_url: str = "redis://localhost:6379/0"
    cors_origins: str = "http://localhost:5173,http://localhost"
    # 任务执行方式：thread 用进程内后台线程（无需 Redis）；celery 投递到队列
    task_executor: str = "thread"

    crawl_page_size: int = 20
    # 一级评论请求间隔基数（秒）：越小越快，触发风控时会自动进入冷却/验证
    crawl_interval_seconds: float = 0.8
    crawl_max_retries: int = 3
    # 单条一级评论最多翻多少页回复（每页 20 条）
    crawl_max_reply_pages: int = 200
    default_max_pages: int = 20
    # 命中风控后的冷却时间（秒）：按连续冷却次数递增，封顶 crawl_cooldown_max_seconds
    crawl_cooldown_seconds: int = 60
    crawl_cooldown_max_seconds: int = 600
    # 连续冷却的最大次数（期间没有任何采集进展），超过后任务转为失败等待人工处理
    crawl_max_cooldowns: int = 10
    # 触发滑块验证（bdturing）时的冷却策略：更长冷却等待风控解除，超过次数后停止自动重试
    crawl_slide_cooldown_seconds: int = 600
    crawl_slide_cooldown_max_seconds: int = 1800
    crawl_max_slide_cooldowns: int = 5
    # 回复接口请求间隔基数（秒）与批量休息：适当提速，命中风控会弹窗手动验证
    crawl_reply_interval_seconds: float = 1.0
    crawl_reply_batch_size: int = 200
    crawl_reply_rest_seconds: float = 10.0

    # 命中滑块验证时自动弹出有头浏览器，由用户手动完成验证（需要桌面环境）
    crawl_verify_enabled: bool = True
    # 单次手动验证窗口最多等待时长（秒）；超时关闭窗口，可在账号池点击「重新验证」
    crawl_verify_timeout: int = 180
    crawl_verify_poll_seconds: float = 1.0

    # 签名服务地址，留空表示接口通道不可用，将直接走浏览器通道
    sign_service_url: str = ""
    # 演示模式：不访问抖音，返回构造数据，便于本地跑通全链路
    crawl_mock: bool = False
    # 浏览器通道是否无头运行；扫码登录、模拟真人默认无头即可
    browser_headless: bool = True
    # 扫码登录是否无头运行；有头模式会弹出 Chrome 窗口，便于手动完成滑块/安全验证
    login_browser_headless: bool = False
    # 浏览器通道每次会话最多点击「展开回复」的次数
    browser_reply_click_limit: int = 300
    # 多账号并发采集的最大账号数（账号池不足时按实际账号数）
    max_concurrent_accounts: int = 4
    # 扫码登录会话有效期（秒）
    login_session_ttl: int = 180

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
