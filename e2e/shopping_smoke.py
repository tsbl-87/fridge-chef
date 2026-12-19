# -*- coding: utf-8 -*-
"""T-162 购物清单 E2E：手动加→勾选→去菜谱页一键加缺料→去重→删除。"""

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
    username = "shop" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)
        page.goto(BASE + "/ui/shopping", wait_until="networkidle")
        page.wait_for_selector("#shoppingPage:not([hidden])")
        assert page.locator("#shoppingEmpty").is_visible()

        page.fill("#shoppingName", "牛奶")
        page.fill("#shoppingQuantity", "2")
        page.fill("#shoppingUnit", "盒")
        with page.expect_response(lambda r: r.url.endswith("/api/shopping/items") and r.request.method == "POST") as info:
            page.click("#shoppingSubmit")
        assert info.value.status == 201, info.value.text()
        page.wait_for_selector("#shoppingList .shopping-row")
        assert "牛奶" in page.locator("#shoppingList").inner_text()
        assert "待买 1 项 · 已买 0 项" in page.locator("#shoppingCount").inner_text()
        item = api("GET", "/api/shopping/items", token=token)["items"][0]
        item_id = item["id"]

        with page.expect_response(
            lambda r: r.url.endswith(f"/api/shopping/items/{item_id}") and r.request.method == "PATCH"
        ) as info2:
            page.check(f"#shopping-done-{item_id}")
        assert info2.value.status == 200
        wait_for_function(page, "document.getElementById('shoppingCount').textContent.includes('待买 0 项')")
        assert "已买 1 项" in page.locator("#shoppingCount").inner_text()

        # 菜谱页：缺的食材一键加入购物清单
        page.goto(BASE + "/ui/recipe/1", wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        with page.expect_response(
            lambda r: r.url.endswith("/api/shopping/from-recipe/1") and r.request.method == "POST"
        ) as info3:
            page.click("#shoppingMissingBtn")
        assert info3.value.status == 201
        added = info3.value.json()
        assert added["count"] > 0
        wait_for_function(page, "document.getElementById('shoppingMissingStatus').textContent.includes('已把')")
        all_items = api("GET", "/api/shopping/items", token=token)["items"]
        assert len(all_items) == added["count"] + 1

        # 再次点击：已存在，不重复添加
        with page.expect_response(
            lambda r: r.url.endswith("/api/shopping/from-recipe/1") and r.request.method == "POST"
        ) as info4:
            page.click("#shoppingMissingBtn")
        assert info4.value.status == 201 and info4.value.json()["count"] == 0
        wait_for_function(page, "document.getElementById('shoppingMissingStatus').textContent.includes('没有缺的食材')")

        page.goto(BASE + "/ui/shopping", wait_until="networkidle")
        page.wait_for_selector("#shoppingPage:not([hidden])")
        assert page.locator("#shoppingList .shopping-row").count() == len(all_items)
        assert f"待买 {len(all_items) - 1} 项 · 已买 1 项" in page.locator("#shoppingCount").inner_text()

        page.once("dialog", lambda dialog: dialog.accept())
        with page.expect_response(lambda r: r.request.method == "DELETE") as info5:
            page.locator(f'#shoppingList .shopping-row[data-id="{item_id}"] button').click()
        assert info5.value.status == 204
        wait_for_function(page, "document.querySelectorAll('#shoppingList .shopping-row').length > 0")
        assert len(api("GET", "/api/shopping/items", token=token)["items"]) == len(all_items) - 1
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        assert not errors, errors
        print("PASS shopping manual add/check, from-recipe missing, dedupe, delete")
        browser.close()


if __name__ == "__main__":
    main()
