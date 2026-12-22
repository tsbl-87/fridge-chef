"""生产配置不得在启用 LLM 时默认按 0 单价估算成本。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings


def _prod(**overrides):
    values = {
        "jwt_secret": "x" * 48,
        "app_env": "production",
        "auth_cookie_secure": True,
        "trusted_hosts": "fridgechef.example.com",
        "jwt_expire_minutes": 60,
        "llm_api_key": "",
    }
    values.update(overrides)
    return Settings(**values)


def test_production_with_llm_rejects_all_zero_prices() -> None:
    with pytest.raises(ValidationError, match="AI 单价"):
        _prod(llm_api_key="test-key-not-real")


def test_production_without_llm_key_can_still_start_with_zero_price() -> None:
    settings = _prod()
    assert settings.llm_api_key == "" and settings.ai_input_price_per_million_cny == 0


@pytest.mark.parametrize(
    "overrides",
    [
        {"ai_input_price_per_million_cny": 2.0},
        {"ai_output_price_per_million_cny": 8.0},
        {"ai_model_prices_json": '{"deepseek-chat":{"input":2,"output":8}}'},
    ],
)
def test_production_with_llm_accepts_explicit_pricing(overrides) -> None:
    settings = _prod(llm_api_key="test-key-not-real", **overrides)
    assert settings.llm_api_key == "test-key-not-real"
