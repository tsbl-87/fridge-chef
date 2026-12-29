"""启动隔离的临时服务并运行仓库内的 Playwright 冒烟测试。

用法：python scripts/run_e2e.py [测试文件 ...]
依赖：pip install -r requirements-e2e.txt；python -m playwright install chromium
"""

from __future__ import annotations

import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
E2E_DIR = ROOT / "e2e"
ARTIFACTS = ROOT / "e2e-artifacts"
TESTS = [
    "accessibility_smoke.py",
    "auth_refresh_smoke.py",
    "chat_empty_center_smoke.py",
    "chat_image_multi_smoke.py",
    "cooking_smoke.py",
    "favorites_smoke.py",
    "fitness_acceptance_smoke.py",
    "health_ui_smoke.py",
    "home_dynamic_smoke.py",
    "personalized_nutrition_smoke.py",
    "mode_access_smoke.py",
    "local_chat_speed_smoke.py",
    "other_speed_smoke.py",
    "progress_smoke.py",
    "recipe_autoplay_smoke.py",
    "recipe_studio_smoke.py",
    "single_file_smoke.py",
    "theme_consistency_smoke.py",
    "weekly_report_smoke.py",
    "photo_meal_smoke.py",
    "recipe_rating_smoke.py",
    "pantry_smoke.py",
    "shopping_smoke.py",
    "cook_history_smoke.py",
    "taste_recommend_smoke.py",
    "recipe_image_fill_smoke.py",
    "direction_switch_smoke.py",
    "keyboard_flow_smoke.py",
    "kitchen_voice_smoke.py",
    "feedback_ui_smoke.py",
    "reminders_ui_smoke.py",
    "voice_browser_fallback_smoke.py",
    "voice_server_http_smoke.py",
    "voice_ws_ui_smoke.py",
    "step_images_smoke.py",
    "voice_ws_real_smoke.py",
    "demo_recording_smoke.py",
]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_ready(url: str, proc: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"服务提前退出，exit={proc.returncode}")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.URLError):
            time.sleep(0.25)
    raise RuntimeError(f"服务在 45 秒内未就绪：{url}")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    selected = sys.argv[1:] or TESTS
    for name in selected:
        if not (E2E_DIR / name).is_file():
            print(f"找不到冒烟测试：{name}", file=sys.stderr)
            return 2

    shutil.rmtree(ARTIFACTS, ignore_errors=True)
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    shots = ARTIFACTS / "screenshots"
    work = ARTIFACTS / "work"
    shots.mkdir()
    work.mkdir()
    db_path = ARTIFACTS / "e2e.db"
    url = f"sqlite:///{db_path.as_posix()}"

    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": url,
            "JWT_SECRET": secrets.token_urlsafe(48),
            "RATE_LIMIT_ENABLED": "1",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "HOME_SUGGESTIONS_AI_ENABLED": "0",
            # 生产默认数据已移除；E2E 仅用显式夹具生成测试样本。
            "FRIDGECHEF_RECIPE_SEED_FILE": str(
                ROOT / "test_support" / "fixtures" / "recipes.json"
            ),
            "FRIDGECHEF_FOOD_CATALOG_FILE": str(
                ROOT / "test_support" / "fixtures" / "food_nutrition.json"
            ),
            "FRIDGECHEF_FOOD_SOURCES_FILE": str(
                ROOT / "test_support" / "fixtures" / "food_sources.json"
            ),
        }
    )
    seeded = subprocess.run(
        [sys.executable, "-m", "test_support.seed_fixtures"],
        cwd=ROOT,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=60,
    )
    if seeded.returncode != 0:
        print(seeded.stdout)
        print(seeded.stderr, file=sys.stderr)
        return 1

    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    server_log = (ARTIFACTS / "server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=env,
        stdout=server_log,
        stderr=subprocess.STDOUT,
    )
    try:
        _wait_ready(base + "/api/health", server)
        test_env = env.copy()
        test_env.update(
            {
                "FRIDGECHEF_BASE_URL": base,
                "FRIDGECHEF_E2E_SCREENSHOTS": str(shots),
                "FRIDGECHEF_E2E_ARTIFACTS": str(work),
            }
        )
        failed: list[str] = []
        skipped: list[str] = []
        for name in selected:
            print(f"=== {name} ===", flush=True)
            started = time.monotonic()
            result = subprocess.run(
                [sys.executable, str(E2E_DIR / name)],
                cwd=ROOT,
                env=test_env,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                timeout=180,
            )
            elapsed = time.monotonic() - started
            if result.stdout.strip():
                print(result.stdout.rstrip())
            if result.returncode == 77:
                skipped.append(name)
                print(f"SKIP {name} ({elapsed:.1f}s)", flush=True)
            elif result.returncode != 0:
                failed.append(name)
                if result.stderr.strip():
                    print(result.stderr.rstrip(), file=sys.stderr)
                print(f"FAIL {name} ({elapsed:.1f}s)", flush=True)
            else:
                print(f"PASS {name} ({elapsed:.1f}s)", flush=True)
        passed = len(selected) - len(failed) - len(skipped)
        print(f"E2E 汇总：{passed}/{len(selected)} 通过，{len(skipped)} 跳过")
        if failed:
            print("失败：" + "、".join(failed), file=sys.stderr)
            return 1
        return 0
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=10)
        server_log.close()


if __name__ == "__main__":
    raise SystemExit(main())
