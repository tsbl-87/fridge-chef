"""E2E 共享路径与环境：所有脚本从仓库根运行，也可由 scripts/run_e2e.py 统一拉起。"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = os.getenv("FRIDGECHEF_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
SHOTS = Path(os.getenv("FRIDGECHEF_E2E_SCREENSHOTS", str(ROOT / "docs" / "screenshots")))
ARTIFACTS = Path(os.getenv("FRIDGECHEF_E2E_ARTIFACTS", str(ROOT / ".e2e-artifacts")))
SHOTS.mkdir(parents=True, exist_ok=True)
ARTIFACTS.mkdir(parents=True, exist_ok=True)
WS = str(ARTIFACTS)
