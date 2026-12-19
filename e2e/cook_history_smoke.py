# -*- coding: utf-8 -*-
"""T-163 做菜历史 E2E：菜谱页点“我做过这道菜”→ 收藏页最近做过的菜列表。"""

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
    username = "cooked" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)
        page.goto(BASE + "/ui/recipe/1", wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        title = page.locator("#recipeTitle").inner_text().strip()
        assert title

        with page.expect_response(lambda r: r.url.endswith("/api/cook-history") and r.request.method == "POST") as info:
            page.click("#cookedBtn")
        assert info.value.status == 201, info.value.text()
        wait_for_function(page, "document.getElementById('cookedStatus').textContent.includes('已记下')")
        assert title in page.locator("#cookedStatus").inner_text() or "已记下" in page.locator("#cookedStatus").inner_text()
        assert api("GET", "/api/cook-history", token=token)["count"] == 1

        # 记第二次
        with page.expect_response(lambda r: r.url.endswith("/api/cook-history") and r.request.method == "POST") as info2:
            page.click("#cookedBtn")
        assert info2.value.status == 201
        rows = api("GET", "/api/cook-history", token=token)
        assert rows["count"] == 2 and rows["items"][0]["recipe_title"] == title

        page.goto(BASE + "/ui/favorites", wait_until="networkidle")
        page.wait_for_selector("#favoritesContent:not([hidden])")
        wait_for_function(page, "document.querySelectorAll('#cookHistoryList li').length === 2")
        assert page.locator("#cookHistoryEmpty").is_hidden()
        assert title in page.locator("#cookHistoryList").inner_text()
        link = page.locator("#cookHistoryList a").first.get_attribute("href")
        assert link == "/ui/recipe/1"
        assert page.locator("#cookHistoryList a").first.evaluate("el => getComputedStyle(el).color") == "rgb(29, 107, 67)"
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        assert not errors, errors
        print("PASS cook history log twice -> favorites recent list")
        browser.close()


if __name__ == "__main__":
    main()
