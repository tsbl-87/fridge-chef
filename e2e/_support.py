"""E2E 共享路径与环境：所有脚本从仓库根运行，也可由 scripts/run_e2e.py 统一拉起。"""
from __future__ import annotations

import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = os.getenv("FRIDGECHEF_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
SHOTS = Path(os.getenv("FRIDGECHEF_E2E_SCREENSHOTS", str(ROOT / "docs" / "screenshots")))
ARTIFACTS = Path(os.getenv("FRIDGECHEF_E2E_ARTIFACTS", str(ROOT / ".e2e-artifacts")))
SHOTS.mkdir(parents=True, exist_ok=True)
ARTIFACTS.mkdir(parents=True, exist_ok=True)
WS = str(ARTIFACTS)


def wait_for_function(page, expression, arg=None, timeout=30000):
    """page.evaluate 轮询替代 wait_for_function；后者在严格 CSP 下使用 eval 会被拦截。"""
    deadline = time.monotonic() + timeout / 1000
    last_error = None
    while time.monotonic() < deadline:
        try:
            result = page.evaluate(expression, arg) if arg is not None else page.evaluate(expression)
            if result:
                return result
        except Exception as exc:  # 页面刷新/尚未就绪时继续轮询
            last_error = exc
        page.wait_for_timeout(50)
    raise TimeoutError(f"wait_for_function 超时: {expression[:120]} {last_error or ''}")
