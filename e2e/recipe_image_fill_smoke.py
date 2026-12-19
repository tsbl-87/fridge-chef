# -*- coding: utf-8 -*-
"""T-165 制定菜谱页菜图上传：识别 → 自动填食材框（可改）→ 非菜图提示；不改冰箱。"""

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
    username = "dishimg" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    api("POST", "/api/pantry/items", {"name": "番茄", "quantity": 1, "unit": "个"}, token)
    before_pantry = api("GET", "/api/pantry/items", token=token)
    state = {"recognized": True, "last_request": None}

    def handle(route):
        request = route.request
        state["last_request"] = request.post_data_json
        if state["recognized"]:
            payload = {
                "recognized": True,
                "dish_name": "番茄炒蛋",
                "main_ingredients": ["番茄", "鸡蛋"],
                "kind": "dish",
                "message": "识别到：番茄炒蛋；主要食材：番茄、鸡蛋",
                "recommendations": [],
            }
        else:
            payload = {"recognized": False, "message": "没认出这道菜，请换一张更清楚的图片，或手动填写食材。", "recommendations": []}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(payload, ensure_ascii=False))

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route("**/api/recipes/recognize", handle)
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)
        page.goto(BASE + "/ui/recipes/new", wait_until="networkidle")
        page.wait_for_selector("#createWorkspace:not([hidden])")
        assert page.locator("#dishPhotoInput").count() == 1
        assert page.locator("#extraIngredients").input_value() == ""
        assert page.locator(".file-picker-button").inner_text() == "选择菜图"
        assert page.locator("#dishPhotoFileName").inner_text() == "尚未选择菜图"

        page.set_input_files(
            "#dishPhotoInput",
            files=[{"name": "dish.jpg", "mimeType": "image/jpeg", "buffer": b"fake jpeg bytes"}],
        )
        assert page.locator("#dishPhotoFileName").inner_text() == "dish.jpg"
        with page.expect_response(lambda r: r.url.endswith("/api/recipes/recognize") and r.request.method == "POST") as info:
            page.click("#recognizeDishBtn")
        assert info.value.status == 200
        wait_for_function(page, "document.getElementById('extraIngredients').value === '番茄、鸡蛋'")
        assert "番茄" in page.locator("#dishPhotoStatus").inner_text()
        assert "已填入" in page.locator("#dishPhotoStatus").inner_text()
        sent = state["last_request"]
        assert sent["mime_type"] == "image/jpeg"
        assert sent["image_base64"].startswith("data:image/jpeg;base64,")
        assert sent["limit"] == 3
        assert api("GET", "/api/pantry/items", token=token) == before_pantry
        print("PASS dish image recognized -> ingredients filled, pantry unchanged")

        page.fill("#extraIngredients", "番茄、鸡蛋、葱")
        assert page.locator("#extraIngredients").input_value() == "番茄、鸡蛋、葱"
        state["recognized"] = False
        page.set_input_files(
            "#dishPhotoInput",
            files=[{"name": "notfood.jpg", "mimeType": "image/jpeg", "buffer": b"fake non-food bytes"}],
        )
        page.click("#recognizeDishBtn")
        wait_for_function(page, "document.getElementById('dishPhotoStatus').textContent.includes('没认出')")
        assert page.locator("#extraIngredients").input_value() == "番茄、鸡蛋、葱"
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        assert not errors, errors
        print("PASS non-food notice keeps edited ingredients")
        browser.close()


if __name__ == "__main__":
    main()
