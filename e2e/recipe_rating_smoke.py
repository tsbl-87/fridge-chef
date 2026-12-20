# -*- coding: utf-8 -*-
"""T-159 菜谱星级评分前端：点星 → POST /rate upsert → 平均分/人数/状态实时更新。"""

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
        return json.loads(response.read().decode("utf-8"))


def main() -> None:
    username = "rate" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    recipe = api("GET", "/api/recipes/1", token=token)
    before_avg, before_count = recipe.get("rating_avg") or 0, int(recipe.get("rating_count") or 0)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)
        page.goto(BASE + "/ui/recipe/1", wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        assert page.locator(".rating-star").count() == 5
        page.wait_for_selector("#ratingSummary:not(:empty)")

        with page.expect_response(lambda r: r.url.endswith("/api/recipes/1/rate") and r.request.method == "POST") as info:
            page.click('.rating-star[data-rating="5"]')
        assert info.value.status == 200
        wait_for_function(
            page,
            f"(() => {{ const t = document.getElementById('ratingSummary').innerText; return t.includes('5.0') && t.includes('{before_count + 1} 人评分'); }})()",
        )
        assert "5.0" in page.locator("#ratingSummary").inner_text()
        assert f"{before_count + 1} 人评分" in page.locator("#ratingSummary").inner_text()
        assert "已打 5 星" in page.locator("#ratingStatus").inner_text()
        assert page.locator('.rating-star[data-rating="5"]').get_attribute("aria-pressed") == "true"
        detail = api("GET", "/api/recipes/1", token=token)
        assert detail["rating_count"] == before_count + 1 and detail["rating_avg"] == 5.0

        # 同一用户改分 → upsert 不增人数
        with page.expect_response(lambda r: r.url.endswith("/api/recipes/1/rate") and r.request.method == "POST") as info2:
            page.click('.rating-star[data-rating="4"]')
        assert info2.value.status == 200
        wait_for_function(
            page,
            f"(() => {{ const t = document.getElementById('ratingSummary').innerText; return t.includes('4.0') && t.includes('{before_count + 1} 人评分'); }})()",
        )
        assert "4.0" in page.locator("#ratingSummary").inner_text()
        assert f"{before_count + 1} 人评分" in page.locator("#ratingSummary").inner_text()
        detail = api("GET", "/api/recipes/1", token=token)
        assert detail["rating_count"] == before_count + 1 and detail["rating_avg"] == 4.0
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        assert not errors, errors
        print("PASS recipe star rating upsert and summary")

        # 未登录时给出中文提示，不写评分（同页清掉 localStorage token 后点星）
        page.evaluate("localStorage.removeItem('fridgechef_token')")
        before = api("GET", "/api/recipes/1", token=token)["rating_count"]
        page.click('.rating-star[data-rating="2"]')
        wait_for_function(
            page, "document.getElementById('ratingStatus').textContent.includes('登录')"
        )
        assert api("GET", "/api/recipes/1", token=token)["rating_count"] == before
        print("PASS logged-out rating notice without write")
        browser.close()


if __name__ == "__main__":
    main()
