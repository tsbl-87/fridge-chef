"""从 app/static/locales/*.json 重建 app/static/locales.js（浏览器全局 window.FridgeChefLocales）。"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCALES_DIR = ROOT / "app" / "static" / "locales"
OUT = ROOT / "app" / "static" / "locales.js"


def build_locales() -> dict[str, dict[str, str]]:
    data = {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(LOCALES_DIR.glob("*.json"))
    }
    OUT.write_text(
        "window.FridgeChefLocales = " + json.dumps(data, ensure_ascii=False) + ";\n",
        encoding="utf-8",
    )
    return data


if __name__ == "__main__":
    built = build_locales()
    print(f"locales.js 已重建：{len(built)} 个语种")
