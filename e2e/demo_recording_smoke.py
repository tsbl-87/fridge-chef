# -*- coding: utf-8 -*-
"""T-79：生成一份可复现的桌面端短录屏（无配音），作为答辩现场演示的备份。"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
import urllib.request
from pathlib import Path

from _support import BASE
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "demo" / "fridgechef-walkthrough.webm"


def api(method: str, path: str, body=None, token=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        text = response.read().decode("utf-8")
        return json.loads(text) if text else None


def main() -> None:
    username = "demo" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    temp_dir = tempfile.mkdtemp(prefix="fridgechef-video-")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                viewport={"width": 1280, "height": 800},
                record_video_dir=temp_dir,
                record_video_size={"width": 1280, "height": 800},
            )
            page = context.new_page()
            page.add_init_script(f"localStorage.setItem('fridgechef_token', {token!r});")
            page.goto(BASE + "/ui", wait_until="networkidle")
            page.wait_for_selector("#chatPanel:not([hidden])")
            page.wait_for_timeout(2500)
            page.goto(BASE + "/ui/recipe/1", wait_until="networkidle")
            page.wait_for_selector("#recipeContent:not([hidden])")
            page.wait_for_timeout(3500)
            page.screenshot(path=str(ROOT / "docs" / "demo" / "walkthrough-recipe.png"))
            page.goto(BASE + "/ui/progress", wait_until="networkidle")
            page.wait_for_timeout(2500)
            page.goto(BASE + "/ui/pantry", wait_until="networkidle")
            page.wait_for_timeout(2500)
            page.goto(BASE + "/ui/settings", wait_until="networkidle")
            page.wait_for_timeout(2500)
            page.goto(BASE + "/ui", wait_until="networkidle")
            page.wait_for_timeout(2500)
            video = page.video
            context.close()
            browser.close()
            video_path = video.path() if video else None
        assert video_path and Path(video_path).is_file(), video_path
        target = Path(video_path)
        if not target.is_file():
            candidates = sorted(Path(temp_dir).glob("*.webm"), key=lambda item: item.stat().st_mtime)
            assert candidates, "没有找到 Playwright 录屏文件"
            target = candidates[-1]
        OUT.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(target), str(OUT))
        assert OUT.stat().st_size > 20_000, OUT.stat().st_size
        print(f"PASS: recorded walkthrough backup ({OUT.stat().st_size} bytes) -> {OUT.relative_to(ROOT)}")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
