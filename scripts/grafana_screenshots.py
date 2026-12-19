r"""T-137 给 Grafana 两个看板截图（用 Playwright，Chromium headless）。

前置：compose 栈已启动、Grafana 在 13000（admin / GRAFANA_ADMIN_PASSWORD，默认 fridgechef-admin）。
用法：C:\...\Python314\python.exe scripts\grafana_screenshots.py
输出：docs/screenshots/grafana/fridgechef-overview.png、fridgechef-alerts.png、
      evaluation/results/grafana-screenshots.json
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GRAFANA = os.environ.get("FRIDGECHEF_GRAFANA_URL", "http://127.0.0.1:13000")
USER = os.environ.get("GRAFANA_USER", "admin")
PASSWORD = os.environ.get("GRAFANA_PASSWORD", "fridgechef-admin")
OUT_DIR = ROOT / "docs" / "screenshots" / "grafana"


def main() -> int:
    health = json.loads(
        urllib.request.urlopen(GRAFANA + "/api/health", timeout=10).read().decode("utf-8")
    )
    if health.get("database") != "ok":
        print("Grafana 未就绪：", health)
        return 2

    from playwright.sync_api import sync_playwright

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1600, "height": 1000},
            locale="zh-CN",
            http_credentials={"username": USER, "password": PASSWORD},
        )
        page = context.new_page()
        for uid, title in (
            ("fridgechef-overview", "运行概览"),
            ("fridgechef-alerts", "告警"),
        ):
            url = f"{GRAFANA}/d/{uid}/{uid}?orgId=1&kiosk&from=now-5m&to=now"
            page.goto(url, wait_until="networkidle", timeout=60000)
            if "/login" in page.url:
                page.fill('input[name="user"]', USER)
                page.fill('input[name="password"]', PASSWORD)
                page.click('button[type="submit"]')
                page.wait_for_timeout(2500)
                page.goto(url, wait_until="networkidle", timeout=60000)
            page.wait_for_timeout(4500)
            page.reload(wait_until="networkidle", timeout=60000)
            page.wait_for_timeout(6000)
            # 滚到底再回顶：触发懒加载/画布重绘，再等 5 秒截图。
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(2500)
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(5000)
            path = OUT_DIR / f"{uid}.png"
            page.screenshot(path=str(path), full_page=True)
            results.append(
                {
                    "uid": uid,
                    "title": title,
                    "url": url,
                    "page_title": page.title(),
                    "path": str(path.relative_to(ROOT)).replace("\\", "/"),
                    "bytes": path.stat().st_size,
                }
            )
        context.close()
        browser.close()

    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "grafana": GRAFANA,
        "screenshots": results,
    }
    out = ROOT / "evaluation" / "results" / "grafana-screenshots.json"
    out.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
