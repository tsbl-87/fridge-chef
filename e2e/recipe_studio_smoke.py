# -*- coding: utf-8 -*-
"""T-49 live acceptance: create a recipe, edit/save it, see it in mine, delete it, mobile."""

import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import wait_for_function
from _support import SHOTS


def api(method, path, body=None, token=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


DRAFT = {
    "title": "番茄牛腩小锅",
    "description": "酸香热乎的一锅炖菜",
    "ingredients": [
        {"name": "牛腩", "amount": "300", "unit": "g"},
        {"name": "番茄", "amount": "2", "unit": "个"},
        {"name": "土豆", "amount": "1", "unit": "个"},
    ],
    "steps": ["牛腩切块焯水。", "番茄炒出汁后加入牛腩。", "加水炖熟后再放土豆。"],
    "time_minutes": 45,
    "difficulty": "medium",
    "servings": 2,
    "calories_kcal": 420,
    "protein_g": 31,
    "carbs_g": 24,
    "fat_g": 18,
    "goal_tags": ["gain_muscle"],
}


def main():
    username = "ui49" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    for name in ("鸡蛋", "番茄"):
        api("POST", "/api/pantry/items", {"name": name, "quantity": 1, "unit": "份"}, token)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 1100})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)

        request_body = {}

        def handle_generate(route):
            request_body.update(route.request.post_data_json or {})
            route.fulfill(status=200, content_type="application/json", body=json.dumps(DRAFT, ensure_ascii=False))

        page.route("**/api/recipes/generate", handle_generate)
        page.goto(BASE + "/ui/recipes/new", wait_until="networkidle")
        page.wait_for_selector("#createWorkspace:not([hidden])")
        assert page.locator(".pantry-pick").count() == 2
        print("PASS: pantry checkboxes render from real GET /api/pantry/items")

        page.click("#generateBtn")
        assert "先勾一样冰箱食材" in page.locator("#generateStatus").inner_text()
        print("PASS: empty ingredient submit is blocked with an actionable message")

        page.locator('.pantry-pick input[value="鸡蛋"]').check()
        page.locator('.pantry-pick input[value="番茄"]').check()
        page.fill("#extraIngredients", "牛腩、土豆\n牛腩")
        page.select_option("#goalSelect", "gain_muscle")
        page.fill("#cuisineInput", "家常")
        page.click("#generateBtn")
        page.wait_for_selector("#recipeEditor:not([hidden])")
        assert request_body["ingredients"] == ["鸡蛋", "番茄"]
        assert request_body["extra_ingredients"] == ["牛腩", "土豆"]
        assert request_body["goal"] == "gain_muscle"
        assert request_body["cuisine"] == "家常"
        assert request_body["servings"] == 2
        assert page.locator("#draftTitle").input_value() == "番茄牛腩小锅"
        assert page.locator("#ingredientRows .ingredient-edit-row").count() == 3
        assert page.locator("#stepRows .step-edit-row").count() == 3
        print("PASS: generate request carries pantry/extra/goal/cuisine/servings and preview is editable")

        page.fill("#draftTitle", "我改过的番茄牛腩小锅")
        page.click("#addStepBtn")
        page.locator("#stepRows textarea").last.fill("最后撒上葱花，尝尝咸淡。")
        page.click("#addIngredientBtn")
        last_ingredient = page.locator("#ingredientRows .ingredient-edit-row").last
        last_ingredient.locator(".ingredient-name").fill("葱")
        last_ingredient.locator(".ingredient-amount").fill("1")
        last_ingredient.locator(".ingredient-unit").fill("根")
        assert page.locator("#ingredientRows .ingredient-edit-row").count() == 4
        assert page.locator("#stepRows .step-edit-row").count() == 4
        unlabeled = page.evaluate(
            "() => Array.from(document.querySelectorAll('input,textarea,select'))"
            ".filter(el => !(el.labels && el.labels.length) && !el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby'))"
            ".map(el => el.id || el.className)"
        )
        assert unlabeled == [], unlabeled
        assert page.locator("h1").count() == 1
        for width in (375, 768, 1024, 1280):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0
        print("PASS: all editor controls have names; widths 375/768/1024/1280 have no horizontal overflow")
        skip_debug = page.evaluate(
            "() => { const el = document.querySelector('.skip-link'); const r = el.getBoundingClientRect();"
            " return {active: document.activeElement.className, bottom: r.bottom, transform: getComputedStyle(el).transform}; }"
        )
        print("skip-link debug:", skip_debug)
        page.evaluate("window.scrollTo(0, 0)")
        page.screenshot(path=str(SHOTS / "T-49-recipe-studio.png"), full_page=True)
        print("PASS: add ingredient and add step work in the preview editor")

        page.click("#saveBtn")
        page.wait_for_selector("#savedActions:not([hidden])")
        assert "已经存进「我的菜谱」" in page.locator("#saveStatus").inner_text()
        mine = api("GET", "/api/recipes/mine", token=token)
        assert len(mine) == 1
        saved = mine[0]
        assert saved["title"] == "我改过的番茄牛腩小锅"
        assert saved["is_custom"] is True and saved["source"] == "ai"
        assert len(saved["steps"]) == 4 and saved["steps"][-1] == "最后撒上葱花，尝尝咸淡。"
        assert any(item["name"] == "葱" for item in saved["ingredients"])
        assert page.locator("#savedViewLink").get_attribute("href").endswith(f"/ui/recipe/{saved['id']}")
        print("PASS: edited preview saved for this user, with AI/source metadata and new steps")

        page.set_viewport_size({"width": 375, "height": 850})
        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert overflow <= 0, overflow
        print("PASS: create editor has no horizontal overflow at 375px")

        page.goto(BASE + "/ui/my-recipes", wait_until="networkidle")
        page.wait_for_selector("#myContent:not([hidden])")
        assert page.locator(".my-recipe-card").count() == 1
        card_text = page.locator(".my-recipe-card").inner_text()
        assert "我改过的番茄牛腩小锅" in card_text
        assert "自定义" in card_text and "AI 生成" in card_text
        assert "kcal" in card_text and "蛋白质" in card_text
        assert page.locator(".my-recipe-actions a").get_attribute("href").endswith(f"/ui/recipe/{saved['id']}")
        page.screenshot(path=str(SHOTS / "T-49-my-recipes.png"), full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0
        print("PASS: my-recipes list shows saved recipe with custom/AI marks, nutrition, detail link; mobile clean")

        page.goto(BASE + f"/ui/recipe/{saved['id']}", wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        assert "我改过的番茄牛腩小锅" in page.locator("#recipeTitle").inner_text()
        assert page.locator("#stepsList .step-item").count() == 4
        print("PASS: existing recipe detail page opens the saved custom recipe")

        page.set_viewport_size({"width": 1280, "height": 1100})
        page.goto(BASE + "/ui/my-recipes", wait_until="networkidle")
        page.wait_for_selector("#myContent:not([hidden])")
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator('button[data-delete-id]').click()
        page.wait_for_selector("#myEmpty:not([hidden])")
        assert page.locator(".my-recipe-card").count() == 0
        assert "已删除" in page.locator("#myStatus").inner_text()
        assert api("GET", "/api/recipes/mine", token=token) == []
        print("PASS: delete button asks for confirmation, removes the recipe and shows the empty state")

        # A failed generation is visible and does not wipe the form.
        page2 = browser.new_page(viewport={"width": 900, "height": 800})
        page2.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)

        def fail_generate(route):
            route.fulfill(status=502, content_type="application/json", body='{"detail":"生成失败，请重试"}')

        page2.route("**/api/recipes/generate", fail_generate)
        page2.goto(BASE + "/ui/recipes/new", wait_until="networkidle")
        page2.wait_for_selector("#createWorkspace:not([hidden])")
        page2.locator(".pantry-pick input").first.check()
        page2.click("#generateBtn")
        wait_for_function(page2, "document.getElementById('generateStatus').textContent.includes('生成失败，请重试')")
        assert page2.locator("#recipeEditor").is_hidden()
        assert page2.locator('.pantry-pick input').first.is_checked()
        print("PASS: 502 generation failure is announced; selected ingredients remain intact")

        assert errors == [], errors
        browser.close()
    print("ALL T-49 RECIPE STUDIO SMOKE CHECKS PASSED")


if __name__ == "__main__":
    main()
