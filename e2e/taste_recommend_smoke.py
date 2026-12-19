# -*- coding: utf-8 -*-
"""T-62 口味多选 + 推荐卡片星级/风味/热量 + 解馋入口（请求 craving=true）。"""

from __future__ import annotations

import json
import time
import urllib.request

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import wait_for_function


def api(method, path, body=None, token=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        text = response.read().decode("utf-8")
        return json.loads(text) if text else None


def main() -> None:
    username = "taste" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    profile = {
        "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
        "activity_level": "moderate", "goal": "maintain",
        "taste_prefs": ["香辣"],
    }
    api("PUT", "/api/profile", profile, token)
    for name in ("鸡蛋", "番茄"):
        api("POST", "/api/pantry/items", {"name": name, "quantity": 1, "unit": "份"}, token)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)

        page.goto(BASE + "/ui/profile", wait_until="networkidle")
        page.wait_for_selector("#profileFormTitle")
        taste_boxes = [page.locator(".taste-options label").nth(i).bounding_box() for i in range(7)]
        assert all(box and box["height"] <= 48 and box["width"] < 160 for box in taste_boxes), taste_boxes
        assert page.locator(".taste-fieldset").bounding_box()["width"] > 420
        assert page.locator("#dietary_restrictions").bounding_box()["y"] < page.locator(".taste-fieldset").bounding_box()["y"]
        assert page.locator('input[name="taste_prefs"][value="香辣"]').is_checked()
        assert not page.locator('input[name="taste_prefs"][value="清淡"]').is_checked()
        page.check('input[name="taste_prefs"][value="清淡"]')
        with page.expect_response(lambda r: r.url.endswith("/api/profile") and r.request.method == "PUT") as saved:
            page.click("#saveBtn")
        assert saved.value.status == 200
        wait_for_function(page, "document.getElementById('saveStatus').textContent.includes('已保存')")
        saved_tastes = api("GET", "/api/profile", token=token)["profile"]["taste_prefs"]
        assert set(saved_tastes) == {"香辣", "清淡"}, saved_tastes
        print("PASS profile taste multi-select save")

        page.goto(BASE + "/ui/progress", wait_until="networkidle")
        page.wait_for_selector("#progressPage:not([hidden])")
        with page.expect_response(lambda r: r.url.endswith("/api/recipes/recommend") and r.request.method == "POST") as first:
            page.click("#recommendBtn")
        assert first.value.status == 200
        page.wait_for_selector(".recommend-item")
        assert page.locator(".recommend-tasty").count() >= 1
        tasty = page.locator(".recommend-tasty").first.inner_text()
        assert "kcal" in tasty and ("★" in tasty or "还没有评分" in tasty), tasty
        req = first.value.request.post_data_json
        assert not req.get("craving")
        print("PASS recommendation card tasty line, no craving by default")

        assert not page.locator("#cravingToggle").is_checked()
        page.check("#cravingToggle")
        with page.expect_response(lambda r: r.url.endswith("/api/recipes/recommend") and r.request.method == "POST") as second:
            page.click("#recommendBtn")
        assert second.value.status == 200
        assert second.value.request.post_data_json.get("craving") is True
        wait_for_function(page, "document.getElementById('recommendStatus').textContent.includes('解馋')")
        assert "还剩" in page.locator("#recommendStatus").inner_text()
        assert "remaining_kcal" in second.value.json()
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        assert not errors, errors
        print("PASS craving toggle request and remaining-kcal status")
        browser.close()


if __name__ == "__main__":
    main()
