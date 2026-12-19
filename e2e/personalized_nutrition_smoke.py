# -*- coding: utf-8 -*-
"""v3.2 live acceptance: profile restrictions save, personalized context and web-reference cards."""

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
    "title": "番茄鸡胸肉",
    "description": "高蛋白的家常快炒",
    "ingredients": [
        {"name": "鸡胸肉", "amount": "150", "unit": "g"},
        {"name": "番茄", "amount": "2", "unit": "个"},
        {"name": "盐", "amount": "少许", "unit": ""},
    ],
    "steps": ["鸡胸肉切片腌制。", "番茄切块下锅炒软。", "加入鸡胸肉炒熟后调味。"],
    "time_minutes": 20,
    "difficulty": "easy",
    "servings": 2,
    "calories_kcal": 360,
    "protein_g": 38,
    "carbs_g": 18,
    "fat_g": 14,
    "goal_tags": ["gain_muscle"],
    "nutrition_notes": "蛋白质较丰富，搭配蔬菜，适合作为一餐的主菜。",
    "personalization_note": "健身目标：增肌；每日参考 2844 kcal，蛋白质 126 g。",
    "research_note": "已参考网络检索的 2 条结果，并结合你的个人情况生成。",
    "references": [
        {"title": "番茄鸡胸肉家常做法", "url": "https://example.test/recipe-a", "snippet": "先腌后炒，最后加番茄。"},
        {"title": "高蛋白番茄鸡胸肉食谱", "url": "https://example.test/recipe-b", "snippet": "搭配主食和蔬菜更均衡。"},
    ],
}


def main():
    username = "nut32" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    profile = {
        "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
        "activity_level": "moderate", "goal": "gain_muscle", "fitness_goals": ["gain_muscle"],
        "allergens": ["花生"], "dietary_restrictions": ["不吃牛肉"],
        "medical_notes": "医嘱：避免含糖饮料",
    }
    saved = api("PUT", "/api/profile", profile, token)
    assert saved["profile"]["allergens"] == ["花生"]
    assert saved["profile"]["dietary_restrictions"] == ["不吃牛肉"]
    assert saved["profile"]["medical_notes"] == "医嘱：避免含糖饮料"
    api("POST", "/api/pantry/items", {"name": "番茄", "quantity": 1, "unit": "份"}, token)
    api("POST", "/api/pantry/items", {"name": "鸡胸肉", "quantity": 1, "unit": "份"}, token)
    print("PASS: profile API stores allergens, dietary restrictions and medical notes")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 1100})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)

        page.goto(BASE + "/ui/profile", wait_until="networkidle")
        page.wait_for_selector("#profilePage:not([hidden])")
        assert page.locator("#allergens").input_value() == "花生"
        assert page.locator("#dietary_restrictions").input_value() == "不吃牛肉"
        assert page.locator("#medical_notes").input_value() == "医嘱：避免含糖饮料"
        page.locator("#allergens").fill("花生、虾")
        page.locator("#dietary_restrictions").fill("不吃牛肉、低糖")
        page.locator("#medical_notes").fill("医嘱：避免含糖饮料")
        page.locator("#saveBtn").click()
        wait_for_function(page, "document.getElementById('saveStatus').textContent.includes('已保存')")
        profile_after = api("GET", "/api/profile", token=token)["profile"]
        assert profile_after["allergens"] == ["花生", "虾"]
        assert profile_after["dietary_restrictions"] == ["不吃牛肉", "低糖"]
        page.screenshot(path=str(SHOTS / "T-92-profile-restrictions.png"), full_page=True)
        print("PASS: profile page prefill and save round-trip dietary restrictions")

        request_body = {}

        def handle_generate(route):
            request_body.update(route.request.post_data_json or {})
            route.fulfill(status=200, content_type="application/json", body=json.dumps(DRAFT, ensure_ascii=False))

        page.route("**/api/recipes/generate", handle_generate)
        page.goto(BASE + "/ui/recipes/new", wait_until="networkidle")
        page.wait_for_selector("#createWorkspace:not([hidden])")
        page.locator('.pantry-pick input[value="番茄"]').check()
        page.locator('.pantry-pick input[value="鸡胸肉"]').check()
        page.click("#generateBtn")
        page.wait_for_selector("#recipeEditor:not([hidden])")
        assert request_body["ingredients"] == ["番茄", "鸡胸肉"]
        assert "增肌" in page.locator("#draftPersonalization").inner_text()
        assert "2844" in page.locator("#draftPersonalization").inner_text()
        assert "营养特点" in page.locator("#draftNutritionNotes").inner_text()
        assert "蛋白质" in page.locator("#draftNutritionNotes").inner_text()
        assert "网络检索的 2 条结果" in page.locator("#draftResearchNote").inner_text()
        assert page.locator("#draftReferenceList a").count() == 2
        assert page.locator("#draftReferenceList a").first.get_attribute("rel") == "noopener noreferrer"
        page.evaluate("window.scrollTo(0, 0)")
        page.screenshot(path=str(SHOTS / "T-93-personalized-recipe.png"), full_page=True)
        for width in (375, 768, 1024, 1280):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0
        print("PASS: preview shows personalization, nutrition characteristics, research note and safe source links")

        page.set_viewport_size({"width": 1280, "height": 1100})
        page.click("#saveBtn")
        page.wait_for_selector("#savedActions:not([hidden])")
        recipe_id = api("GET", "/api/recipes/mine", token=token)[0]["id"]
        page.goto(BASE + f"/ui/recipe/{recipe_id}", wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        assert "营养特点（估算）" in page.locator("#recipeNutritionNote").inner_text()
        print("PASS: saved recipe detail shows a computed nutrition-characteristics line")

        assert errors == [], errors
        browser.close()
    print("ALL v3.2 PERSONALIZED NUTRITION SMOKE CHECKS PASSED")


if __name__ == "__main__":
    main()
