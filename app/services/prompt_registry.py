"""T-149 Prompt 版本注册表：system.v1.md + sha256，评测结果记录同版本。"""

from __future__ import annotations

import hashlib
from pathlib import Path

PROMPT_NAME = "system"
PROMPT_VERSION = "v1"
PROMPT_ID = f"{PROMPT_NAME}.{PROMPT_VERSION}"
PROMPT_FILE = Path(__file__).resolve().parent.parent / "prompts" / f"{PROMPT_ID}.md"


def system_prompt() -> str:
    return PROMPT_FILE.read_text(encoding="utf-8")


def prompt_metadata() -> dict[str, str]:
    text = system_prompt()
    return {
        "id": PROMPT_ID,
        "name": PROMPT_NAME,
        "version": PROMPT_VERSION,
        "file": f"app/prompts/{PROMPT_FILE.name}",
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }
