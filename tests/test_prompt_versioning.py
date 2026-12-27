"""T-149 Prompt 版本：system.v1.md + sha256 元数据 + agent 加载的是同一份。"""

from __future__ import annotations

from app.services import agent
from app.services.prompt_registry import (
    PROMPT_FILE,
    PROMPT_ID,
    PROMPT_VERSION,
    prompt_metadata,
    system_prompt,
)


def test_prompt_file_named_with_version_and_metadata_consistent() -> None:
    assert PROMPT_ID == "system.v6" and PROMPT_VERSION == "v6"
    assert PROMPT_FILE.name == "system.v6.md" and PROMPT_FILE.exists()
    text = system_prompt()
    assert text.strip()
    meta = prompt_metadata()
    assert meta["id"] == PROMPT_ID
    assert meta["version"] == PROMPT_VERSION
    assert meta["file"] == "app/prompts/system.v6.md"
    assert len(meta["sha256"]) == 64
    assert "FridgeChef 健康饮食管家" in text
    assert "回答收尾（一次最多一个追问）" in text
    assert "医疗红线、急症或就医提示后不追问" in text


def test_agent_uses_versioned_prompt_registry() -> None:
    assert agent.system_prompt is system_prompt
    # 历史未版本化文件不应再存在（避免改了旧文件却没改注册表）
    assert not (PROMPT_FILE.parent / "system.md").exists()
