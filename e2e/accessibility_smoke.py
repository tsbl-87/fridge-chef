# -*- coding: utf-8 -*-
"""T-152 无障碍/375px 自动审计：8 个页面标题/lang/地标/控件名称/图片 alt/横向溢出。"""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

from _support import BASE

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "evaluation" / "results" / "accessibility-audit.json"
ROUTES = [
    "/ui", "/ui/recipe/1", "/ui/profile", "/ui/progress", "/ui/report", "/ui/pantry",
    "/ui/shopping", "/ui/recipes/new", "/ui/my-recipes", "/ui/favorites", "/ui/settings",
]

AUDIT_JS = r"""
() => {
  const issues = [];
  const visible = (el) => {
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const describe = (el) => (el.outerHTML || el.tagName).replace(/\s+/g, ' ').slice(0, 180);
  if (!document.documentElement.lang) issues.push('html lang 缺失');
  if (!document.title.trim()) issues.push('title 为空');
  const mains = Array.from(document.querySelectorAll('main')).filter(visible);
  if (mains.length !== 1) issues.push('可见 main 数量=' + mains.length);
  const h1 = Array.from(document.querySelectorAll('h1')).filter(visible);
  if (h1.length === 0) issues.push('无可见 h1');
  if (h1.length > 1) issues.push('可见 h1 多于 1 个');

  const controls = Array.from(document.querySelectorAll(
    'button, a[href], [role="button"], input:not([type="hidden"]), select, textarea'
  ));
  for (const el of controls) {
    if (!visible(el) || el.disabled) continue;
    const tag = el.tagName.toLowerCase();
    if (tag === 'input' || tag === 'select' || tag === 'textarea') {
      const name = (el.getAttribute('aria-label') || '').trim()
        || (el.getAttribute('aria-labelledby') && document.getElementById(el.getAttribute('aria-labelledby')))
        || (el.labels && el.labels.length);
      if (!name) issues.push('表单控件缺标签: ' + describe(el));
    } else {
      const name = (el.getAttribute('aria-label') || '').trim()
        || (el.textContent || '').replace(/\s+/g, ' ').trim()
        || (el.getAttribute('title') || '').trim();
      if (!name) issues.push('控件无可访问名: ' + describe(el));
    }
  }
  for (const img of Array.from(document.querySelectorAll('img')).filter(visible)) {
    if (!img.hasAttribute('alt')) issues.push('img 缺 alt: ' + (img.getAttribute('src') || '').slice(0, 80));
  }
  return {title: document.title, issues: Array.from(new Set(issues)).slice(0, 40)};
}
"""


def api(method: str, path: str, body=None, token: str | None = None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> None:
    username = "a11y" + str(int(time.time() * 1000))[-8:]
    registered = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})
    token = registered["access_token"]
    api(
        "PUT",
        "/api/profile",
        {
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "maintain",
        },
        token,
    )
    api("POST", "/api/pantry/items", {"name": "鸡蛋", "quantity": 3, "unit": "个"}, token)

    results = []
    issues_total: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)
        page_errors: list[str] = []
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        for route in ROUTES:
            page.goto(BASE + route, wait_until="networkidle")
            page.wait_for_timeout(200)
            report = page.evaluate(AUDIT_JS)
            page.set_viewport_size({"width": 375, "height": 812})
            page.wait_for_timeout(150)
            overflow = page.evaluate(
                "document.documentElement.scrollWidth > window.innerWidth + 1"
            )
            page.set_viewport_size({"width": 1280, "height": 1000})
            route_issues = list(report["issues"])
            if overflow:
                route_issues.append("375px 横向溢出 scrollWidth>innerWidth")
            results.append(
                {"route": route, "title": report["title"], "issues": route_issues, "mobile_overflow": overflow}
            )
            issues_total.extend(f"{route}: {issue}" for issue in route_issues)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "routes_checked": len(ROUTES),
        "checks": ["html[lang]", "title", "main 唯一", "h1 唯一", "可见控件可访问名", "表单控件有 label/aria", "img alt", "375px 不横向溢出"],
        "issues": issues_total,
        "page_errors": page_errors,
        "results": results,
        "passed": not issues_total and not page_errors,
        "not_checked": ["颜色对比度", "200% 缩放", "屏幕阅读器实测", "全键盘流程", "真实移动键盘遮挡"],
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False)[:1500])
    if issues_total or page_errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
