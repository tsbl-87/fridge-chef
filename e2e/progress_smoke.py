# -*- coding: utf-8 -*-
"""T-44 UI smoke: progress bars, meal logging, weight chart, recipe prefill, mobile."""

import json
import time
import urllib.request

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


def main():
    username = "ui44" + str(int(time.time() * 1000))[-8:]
    registered = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})
    token = registered["access_token"]
    api(
        "PUT",
        "/api/profile",
        {
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "lose_fat",
            "fitness_goals": ["lose_fat"], "target_weight_kg": 65,
        },
        token,
    )
    before = api("GET", "/api/fitness/progress", token=token)
    calorie_target = before["calories"]["target"]
    protein_target = before["protein_g"]["target"]
    assert calorie_target == 2194 and protein_target == 126, before
    print("PASS profile setup targets", calorie_target, protein_target)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)

        page.goto(BASE + "/ui/progress", wait_until="networkidle")
        page.wait_for_selector("#progressPage:not([hidden])")
        assert page.locator("#progressEmpty").count() == 0
        assert "2194" in page.locator("#progressSummary").inner_text()
        assert page.locator("#mealEmpty").is_visible()
        assert page.locator("#weightEmpty").is_visible()
        weight_box = page.locator(".weight-entry-card").bounding_box()
        forms_box = page.locator(".progress-forms").bounding_box()
        assert weight_box["width"] > forms_box["width"] - 2, (weight_box, forms_box)
        input_box = page.locator("#weightInput").bounding_box()
        submit_box = page.locator("#weightSubmit").bounding_box()
        assert abs((input_box["y"] + input_box["height"]) - (submit_box["y"] + submit_box["height"])) <= 2
        for label in ("从菜谱里选一道", "餐次", "份数", "体重（kg）"):
            assert page.get_by_label(label).count() == 1, label
        assert page.locator("#recipeSelect option").count() >= 30
        assert page.locator("#recipeSelect option", has_text="番茄炒蛋").count() >= 1
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        print("PASS initial load: targets, empty states, labels, recipe options")

        tomato = page.locator("#recipeSelect option", has_text="番茄炒蛋").first.get_attribute("value")
        page.select_option("#recipeSelect", value=tomato)
        page.select_option("#mealType", "lunch")
        page.fill("#servings", "1")
        preview = page.locator("#mealPreview").inner_text()
        assert "260" in preview and "18" in preview, preview
        page.click("#mealSubmit")
        wait_for_function(page,
            "document.getElementById('mealStatus').textContent.includes('已记下这餐，今日进度已更新。')"
        )
        summary = page.locator("#progressSummary").inner_text()
        assert summary == (
            "已摄入 260 / 2194 kcal，18 / 126 g，剩余 1934 kcal，108 g。"
        ), summary
        assert page.locator("#mealCount").inner_text() == "共 1 条"
        assert page.locator(".meal-item").count() == 1
        assert "番茄炒蛋" in page.locator(".meal-name").inner_text()
        assert page.locator("#caloriePercent").inner_text() == "12%"
        assert page.locator("#mealEmpty").is_hidden()
        assert float(page.locator("#calorieProgress").get_attribute("value")) == 260
        assert page.locator("#calorieProgress").get_attribute("max") == "2194"
        print("PASS meal log: progress bars, summary text, meal list update")

        first_weight = page.locator("#weightSubmit")
        page.fill("#weightInput", "70")
        first_weight.click()
        wait_for_function(page, "document.getElementById('latestWeight').textContent === '70 kg'")
        wait_for_function(page,
            "document.getElementById('weightStatus').textContent.includes('已记录体重 70 kg')"
        )
        page.fill("#weightInput", "68.5")
        first_weight.click()
        wait_for_function(page, "document.getElementById('weightChange').textContent.includes('−1.5')")
        assert page.locator("#latestWeight").inner_text() == "68.5 kg"
        assert page.locator("#weightChange").inner_text() == "比上次 −1.5 kg"
        assert page.locator("#weightTarget").inner_text() == "距目标还有 3.5 kg"
        assert page.locator("#weightHistory li").count() == 2
        assert page.locator("#weightChartWrap").is_visible()
        assert "从 70 kg 到 68.5 kg" in (page.locator("#weightChartDesc").text_content() or "")
        points = page.locator("#weightChartLine").get_attribute("points")
        assert points and len(points.split()) == 2, points
        assert "下降" in page.locator("#weightTrendBadge").inner_text()
        print("PASS weight log: two records, change -1.5, target 3.5, SVG line, history")

        page.screenshot(path=str(SHOTS / "T-44-progress.png"), full_page=True)
        page.set_viewport_size({"width": 375, "height": 812})
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#progressPage:not([hidden])")
        assert page.locator("#weightHistory li").count() == 2
        assert page.locator(".meal-item").count() == 1
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        page.screenshot(path=str(SHOTS / "T-44-progress-mobile.png"), full_page=True)
        print("PASS mobile: 375px, no horizontal overflow, data persists after reload")

        page.set_viewport_size({"width": 1280, "height": 1000})
        page.goto(BASE + "/ui/recipe/" + tomato, wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        assert page.locator("#logMealLink").is_visible()
        href = page.locator("#logMealLink").get_attribute("href")
        assert href == "/ui/health?tab=today&recipe=" + tomato, href
        page.locator("#logMealLink").click()
        page.wait_for_selector("#progressPage:not([hidden])")
        assert page.locator("#recipeSelect").input_value() == tomato
        assert "已帮你选好菜谱" in page.locator("#mealStatus").inner_text()
        print("PASS recipe detail -> progress prefilled with recipe")

        page.locator(".meal-undo").click()
        wait_for_function(page, "document.getElementById('mealStatus').textContent.includes('已撤销')")
        assert page.locator("#mealEmpty").is_visible()
        assert page.locator(".meal-item").count() == 0
        assert "已摄入 0 /" in page.locator("#progressSummary").inner_text()
        print("PASS undo meal updates progress back to zero")

        anonymous = browser.new_context(viewport={"width": 800, "height": 700})
        anon_page = anonymous.new_page()
        anon_errors = []
        anon_page.on("pageerror", lambda e: anon_errors.append(str(e)))
        anon_page.goto(BASE + "/ui/progress", wait_until="networkidle")
        anon_page.wait_for_selector("#progressError:not([hidden])")
        assert "请先登录" in anon_page.locator("#progressErrorText").inner_text()
        assert anon_errors == []
        anonymous.close()
        print("PASS logged-out error state is explicit")

        assert errors == [], errors
        browser.close()
    print("ALL T-44 PROGRESS UI SMOKE CHECKS PASSED")


if __name__ == "__main__":
    main()
