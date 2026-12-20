# -*- coding: utf-8 -*-
"""T-189：菜谱步骤图数据字段 + 前端按步展示（缺图步骤正常不显示图）。"""

from __future__ import annotations

import json
import time
import urllib.request

from _support import BASE, wait_for_function
from playwright.sync_api import sync_playwright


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
    username = "stepimg" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    image_path = "/static/swagger-ui/favicon-32x32.png"
    draft = {
        "title": "步骤图冒烟菜",
        "description": "仅用于步骤图展示验证",
        "ingredients": [
            {"name": "番茄", "amount": "1 个"},
            {"name": "鸡蛋", "amount": "2 个"},
        ],
        "steps": ["番茄切块", "鸡蛋打散", "下锅合炒"],
        "step_images": [image_path],
        "time_minutes": 15,
        "difficulty": "easy",
        "servings": 1,
        "calories_kcal": 220,
        "protein_g": 12,
    }
    recipe = api("POST", "/api/recipes/custom", draft, token)
    assert recipe.get("step_images") == [image_path], recipe
    recipe_id = recipe["id"]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 1000})
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.add_init_script(f"localStorage.setItem('fridgechef_token', {token!r});")
        page.goto(BASE + f"/ui/recipe/{recipe_id}", wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        page.wait_for_selector("#stepsList .step-item.has-step-image img")
        items = page.locator("#stepsList .step-item")
        assert items.count() == 3
        first_image = items.nth(0).locator("img")
        assert first_image.get_attribute("alt") == "第 1 步图解"
        assert first_image.get_attribute("src") == image_path
        wait_for_function(page, "document.querySelector('#stepsList .step-figure img').naturalWidth > 0")
        assert items.nth(0).locator("figure.step-figure").count() == 1
        assert items.nth(1).locator("figure.step-figure").count() == 0
        assert items.nth(2).locator("figure.step-figure").count() == 0
        assert "番茄切块" in items.nth(0).inner_text()
        assert not errors, errors
        print("PASS: saved step_images renders per-step figure and missing steps stay text-only")
        browser.close()


if __name__ == "__main__":
    main()
