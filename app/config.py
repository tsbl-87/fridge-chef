"""应用配置：全部从环境变量 / .env 读取（T-07）。"""

from functools import lru_cache
from pathlib import Path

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

    vision_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    vision_api_key: str = ""
    vision_model: str = "qwen-vl-plus"
    mock_vision: bool = False

    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 24 * 60

    rate_limit_enabled: bool = True
    auth_rate_limit_per_minute: int = 30
    login_rate_limit_per_minute: int = 10
    ai_rate_limit_per_minute: int = 20
    ai_daily_request_limit: int = 200

    database_url: str = "sqlite:///data/fridgechef.db"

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


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
