"""应用配置：全部从环境变量 / .env 读取（T-07）。"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent

INSECURE_JWT_SECRETS = {
    "",
    "dev-only-change-me-please-use-a-32-byte-secret",
    "change-me-to-a-random-string-at-least-32-bytes",
}


class Settings(BaseSettings):
    """Settings 的字段名 = 环境变量名（大小写不敏感）。"""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    llm_base_url: str = "https://api.deepseek.com"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"
    # 对话优先用本地确定性推理完整回答（目标 1 秒内）；本地答不了的再交给云端模型。
    chat_fast_path: bool = True
    # 可选硬开关：只允许本地回答，完全不调用云端模型。默认保留云端兜底。
    chat_local_only: bool = False
    # 首页建议先返回本地规则版，模型结果在后台刷新并缓存；显式传入模型客户端时仍同步返回。
    home_suggestions_fast_path: bool = True
    # 制定菜谱先走本地确定性草稿，不联网、不等待模型；需要旧模型质量时可显式关闭。
    recipe_generate_fast_path: bool = True

    vision_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    vision_api_key: str = ""
    vision_model: str = "qwen-vl-plus"
    mock_vision: bool = False
    # 多模态模型（尤其推理型视觉模型）单次响应可能超过 30 秒；可用环境变量覆盖。
    vision_timeout_seconds: float = 90.0

    app_env: str = "development"
    # 逗号分隔；生产必须换成真实域名（不能含 localhost / *），本地默认只放行本机。
    trusted_hosts: str = "127.0.0.1,localhost,testserver"
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60
    refresh_token_expire_days: int = 30
    # 过期 token 清理间隔（秒）；0 = 只做启动时清理、不起后台循环
    token_cleanup_interval_seconds: int = 3600
    # 到期提醒扫描间隔（秒）；0 = 只做启动时扫描、不起后台循环
    reminder_scan_interval_seconds: int = 60
    # 浏览器会话 Cookie：登录/刷新写入 HttpOnly access+refresh 与可读 CSRF Cookie
    auth_cookie_enabled: bool = True
    # 生产 HTTPS 部署必须设为 1（本地 http 调试保持 0）
    auth_cookie_secure: bool = False

    # 进程内共享 HTTP 连接池（每个 worker 一份；滚动扩缩容按 worker 数 × 上限估算）
    http_pool_max_connections: int = 32
    http_pool_max_keepalive: int = 16
    http_pool_timeout_seconds: float = 60.0
    web_timeout_seconds: float = 15.0
    # 公开营养数据库 USDA FoodData Central（DEMO_KEY 是官方低配额演示 key）
    usda_fdc_api_key: str = "DEMO_KEY"
    food_data_timeout_seconds: float = 12.0

    # 可观测性 v2：LOG_JSON=1 时访问日志输出单行 JSON（含 request_id / user_id / client_ip）
    log_json: bool = False
    # 可选 OpenTelemetry 链路追踪（默认关闭；OTEL_ENABLED=1 开启）
    otel_enabled: bool = False
    otel_service_name: str = "fridgechef"
    # 例：http://127.0.0.1:4318/v1/traces；留空则只建 span 不导出
    otel_exporter_otlp_endpoint: str = ""
    otel_exporter_timeout_seconds: float = 5.0
    # 根 span 采样比例 0~1（1=全采样；ParentBased：有上游 traceparent 时跟随上游的 sampled 决定）
    otel_sample_ratio: float = 1.0
    # /api/metrics/prometheus 的抓取令牌（Prometheus 用 Authorization: Bearer <token>，不需要用户登录）
    metrics_scrape_token: str = ""

    rate_limit_enabled: bool = True
    # database = SQLite 共享固定窗口（多 worker 可见、重启不清零）；memory = 进程内滑动窗口
    rate_limit_backend: Literal["database", "memory", "redis"] = "database"
    # 可选 Redis 共享限流（RATE_LIMIT_BACKEND=redis）
    redis_url: str = "redis://127.0.0.1:6379/0"
    redis_timeout_seconds: float = 1.0
    # redis 后端是否用 Redis Cluster（redis-py RedisCluster 按 key slot 路由；REDIS_URL 可写一个种子节点）
    redis_cluster: bool = False
    # 周计划缓存后端：memory = 仅进程内 TTL 缓存；redis = 进程内 + Redis 跨进程共享（复用 REDIS_URL）
    meal_plan_cache_backend: Literal["memory", "redis"] = "memory"
    auth_rate_limit_per_minute: int = 30
    login_rate_limit_per_minute: int = 10
    ai_rate_limit_per_minute: int = 20
    ai_daily_request_limit: int = 200
    # 每用户 AI token 预算（prompt + completion，按 UTC 自然日/月）；0 表示不限
    ai_daily_token_limit: int = 500_000
    ai_monthly_token_limit: int = 5_000_000
    # 每次 AI 请求先预留的 token 上限（不足则只预留剩余额度；0 = 关闭预留）
    ai_request_token_reserve: int = 8_000
    # 预留租约：正常完成时 finally 立即释放；进程崩溃后最多占用这么久
    ai_reservation_ttl_seconds: int = 600
    # 可选 token 计价（人民币 / 每百万 token）；默认 0 = 未配价（只报 token 数，估值为 0）
    # 只做粗估：prompt_tokens（含缓存命中）都按输入价；不是账单金额。
    ai_input_price_per_million_cny: float = 0.0
    ai_output_price_per_million_cny: float = 0.0
    # 按模型覆盖单价（JSON）：{"deepseek-flash": {"input": 2, "output": 8}}，单位同上；
    # 没列出的模型回落到上面的全局单价。可用命令：AI_MODEL_PRICES_JSON='{"m": {"input":1,"output":2}}'
    ai_model_prices_json: str = ""

    database_url: str = "sqlite:///data/fridgechef.db"
    # 首页的快捷问法与轮播文案：有模型 Key 时由模型按用户喜好动态生成，失败自动回落规则版
    home_suggestions_ai_enabled: bool = True
    home_suggestions_ai_timeout_seconds: float = 60.0

    @property
    def has_llm_key(self) -> bool:
        return bool(self.llm_api_key)

    @property
    def has_vision_key(self) -> bool:
        return bool(self.vision_api_key)

    @model_validator(mode="after")
    def validate_jwt_secret(self) -> "Settings":
        if self.jwt_secret in INSECURE_JWT_SECRETS or len(self.jwt_secret) < 32:
            raise ValueError(
                "JWT_SECRET 必须设置为至少 32 个字符的随机字符串；"
                "可运行 `python -c \"import secrets; print(secrets.token_urlsafe(48))\"` 生成。"
            )
        return self

    @model_validator(mode="after")
    def validate_production_defaults(self) -> "Settings":
        """生产环境不允许带着本地开发默认值启动。"""
        if self.app_env.strip().lower() not in {"production", "prod"}:
            return self
        if not self.auth_cookie_secure:
            raise ValueError("生产环境必须设置 AUTH_COOKIE_SECURE=1")
        if self.jwt_expire_minutes > 60:
            raise ValueError("生产环境 JWT_EXPIRE_MINUTES 不能超过 60")
        hosts = [item.strip().lower() for item in self.trusted_hosts.split(",") if item.strip()]
        local_names = {"localhost", "127.0.0.1", "::1", "[::1]", "testserver"}
        if not hosts or "*" in hosts or any(host in local_names for host in hosts):
            raise ValueError("生产环境 TRUSTED_HOSTS 必须是真实域名，不能包含 localhost 或 *")
        if self.llm_api_key and not (
            self.ai_input_price_per_million_cny > 0
            or self.ai_output_price_per_million_cny > 0
            or self.ai_model_prices_json.strip()
        ):
            raise ValueError(
                "生产环境启用 LLM 时必须配置 AI 单价（AI_INPUT_PRICE_PER_MILLION_CNY、"
                "AI_OUTPUT_PRICE_PER_MILLION_CNY 或 AI_MODEL_PRICES_JSON），不能默认按 0 估算成本"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
