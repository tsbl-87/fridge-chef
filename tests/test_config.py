"""T-07 验收：配置从环境变量 / .env 读取。"""

from app.config import Settings


def test_defaults() -> None:
    settings = Settings(_env_file=None)
    assert settings.llm_model == "deepseek-chat"
    assert settings.vision_model == "qwen-vl-plus"
    assert settings.mock_vision is False


def test_reads_env(monkeypatch) -> None:
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("MOCK_VISION", "1")
    monkeypatch.setenv("LLM_API_KEY", "test-key")

    settings = Settings(_env_file=None)

    assert settings.llm_model == "test-model"
    assert settings.mock_vision is True
    assert settings.has_llm_key is True
