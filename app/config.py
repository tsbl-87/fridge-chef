"""应用配置：全部从环境变量 / .env 读取（T-07）。"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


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

    jwt_secret: str = "dev-only-change-me-please-use-a-32-byte-secret"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 24 * 60

    database_url: str = "sqlite:///data/fridgechef.db"

    @property
    def has_llm_key(self) -> bool:
        return bool(self.llm_api_key)

    @property
    def has_vision_key(self) -> bool:
        return bool(self.vision_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
