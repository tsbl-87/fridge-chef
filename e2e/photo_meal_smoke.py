# -*- coding: utf-8 -*-
"""T-157 拍照记餐前端：上传→估算草稿（不打 API 真模型，route 拦截）→改 0.5 份确认→ photo meal 入账。"""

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
    username = "photo" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    state = {"recognized": True}

    def handle_estimate(route):
        if state["recognized"]:
            payload = {
                "recognized": True,
                "dish_name": "番茄炒蛋配米饭",
                "portion": "1 盘（约350g）",
                "calories_kcal": 520,
                "protein_g": 22,
                "carbs_g": 60,
                "fat_g": 20,
                "confidence": "medium",
                "notice": "",
                "disclaimer": "AI 估算 ±20%，仅供参考",
                "source": "photo",
            }
        else:
            payload = {
                "recognized": False,
                "notice": "没认出食物，请重拍或手动输入",
                "disclaimer": "AI 估算 ±20%，仅供参考",
            }
        route.fulfill(status=200, content_type="application/json", body=json.dumps(payload, ensure_ascii=False))

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        page.route("**/api/fitness/meals/estimate", handle_estimate)
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)
        page.goto(BASE + "/ui/progress", wait_until="networkidle")
        page.wait_for_selector("#progressPage:not([hidden])")
        assert page.locator("#photoInput").count() == 1
        assert page.locator("#photoMealTitle").inner_text() == "拍一张餐盘照"
        assert page.locator(".photo-meal-card .file-picker-button").inner_text() == "选择照片"
        assert page.locator("#photoFileName").inner_text() == "尚未选择照片"

        page.set_input_files(
            "#photoInput",
            files=[{"name": "plate.jpg", "mimeType": "image/jpeg", "buffer": b"fake plate photo"}],
        )
        assert page.locator("#photoFileName").inner_text() == "plate.jpg"
        page.click("#photoEstimateBtn")
        page.wait_for_selector("#photoDraft:not([hidden])")
        assert "番茄炒蛋配米饭" in page.locator("#photoDishName").inner_text()
        assert "520" in page.locator("#photoNumbers").inner_text()
        assert "±20%" in page.locator("#photoConfidence").inner_text()
        # 估算草稿不能写库
        assert api("GET", "/api/fitness/meals", token=token) == []

        page.fill("#photoServings", "0.5")
        page.select_option("#photoMealType", "dinner")
        with page.expect_response(lambda r: r.url.endswith("/api/fitness/meals") and r.request.method == "POST") as info:
            page.click("#photoConfirmBtn")
        assert info.value.status == 201, info.value.text()
        page.wait_for_timeout(700)
        page.wait_for_selector("#progressPage:not([hidden])")
        rows = api("GET", "/api/fitness/meals", token=token)
        assert len(rows) == 1, rows
        assert rows[0]["source"] == "photo" and rows[0]["recipe_id"] is None
        assert rows[0]["dish_name"] == "番茄炒蛋配米饭"
        assert rows[0]["calories_kcal"] == 260 and rows[0]["protein_g"] == 11
        assert rows[0]["meal_type"] == "dinner"
        print("PASS photo estimate draft, 0.5 servings confirm -> photo meal")

        # 非食物：固定文案，不出草稿
        state["recognized"] = False
        page.set_input_files(
            "#photoInput",
            files=[{"name": "notfood.jpg", "mimeType": "image/jpeg", "buffer": b"not a plate"}],
        )
        page.click("#photoEstimateBtn")
        wait_for_function(
            page, "document.getElementById('photoStatus').textContent.includes('没认出食物')"
        )
        assert "没认出食物，请重拍或手动输入" in page.locator("#photoStatus").inner_text()
        assert page.locator("#photoDraft").is_hidden()
        print("PASS non-food notice without draft")
        browser.close()


if __name__ == "__main__":
    main()
