"""T-45 live acceptance: profile gate, goal recommendation cards, formula targets, disclaimer."""

import json
import time
import urllib.error
import urllib.request

from _support import BASE, SHOTS, wait_for_function
from playwright.sync_api import sync_playwright


def api(method, path, body=None, token=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def main():
    username = "fit45" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(f"localStorage.setItem('fridgechef_token', {token!r});")

        # AC-11c: 新用户先展示系统默认参考画像；明确提示不是真实身体数据，同时不再阻止推荐。
        page.goto(BASE + "/ui/progress", wait_until="networkidle")
        page.wait_for_selector("#progressPage:not([hidden])")
        assert page.locator("#referenceProfileNote").is_visible()
        assert "参考画像" in page.locator("#referenceProfileNote").inner_text()
        page.click("#recommendBtn")
        wait_for_function(page, "document.querySelectorAll('.recommend-item').length === 3")
        assert "先完善健身档案" not in page.locator("#recommendStatus").inner_text()
        print("PASS AC-11c: default reference profile is clearly labelled and still allows recommendations")

        profile = {
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "gain_muscle",
            "fitness_goals": ["gain_muscle"], "target_weight_kg": 75,
        }
        saved = api("PUT", "/api/profile", profile, token)
        targets = saved["targets"]
        assert round(targets["bmr"], 2) == 1673.75
        assert round(targets["tdee"], 2) == 2594.31
        assert targets["calorie_target_kcal"] == 2844
        assert targets["protein_target_g"] == 126
        print("PASS AC-11a: profile save shows BMR/TDEE/2844 kcal/126 g")

        for name in ("番茄", "鸡蛋"):
            api("POST", "/api/pantry/items", {"name": name, "quantity": 1, "unit": "份"}, token)
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#progressPage:not([hidden])")
        assert page.locator(".page-disclaimer:visible").is_visible()
        assert "营养数据为估算，仅供参考，不构成医疗建议。" in page.locator(".page-disclaimer:visible").inner_text()
        print("PASS AC-16a: nutrition result page shows the required disclaimer")

        page.click("#recommendBtn")
        wait_for_function(page, "document.querySelectorAll('.recommend-item').length === 3")
        rows = api("POST", "/api/recipes/recommend", {"limit": 3}, token)["recommendations"]
        titles = page.locator(".recommend-link").all_inner_texts()
        assert titles == [row["recipe"]["title"] for row in rows]
        first = page.locator(".recommend-item").first.inner_text()
        assert "kcal · 蛋白质" in first
        assert "目标匹配" in first
        assert "匹配食材：" in first
        assert "缺少食材：" in first
        assert "预计用时：" in first
        assert any(row["goal_fit"] > 0 for row in rows)
        page.screenshot(
            path=str(SHOTS / "T-45-fitness-recommendation.png"),
            full_page=True,
        )
        print("PASS AC-12a/c: goal recommendation list, kcal/protein, goal fit, matched/missing/time")

        # AC-11b + AC-11d: the second target is a different formula branch and persists after reload.
        api("PUT", "/api/profile", {**profile, "goal": "lose_fat", "fitness_goals": ["lose_fat"]}, token)
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#progressPage:not([hidden])")
        assert "2194" in page.locator("#progressSummary").inner_text()
        page.click("#recommendBtn")
        wait_for_function(page, "document.querySelectorAll('.recommend-item').length === 3")
        fat_rows = api("POST", "/api/recipes/recommend", {"limit": 3}, token)["recommendations"]
        assert page.locator(".recommend-link").all_inner_texts() == [row["recipe"]["title"] for row in fat_rows]
        assert all((row["recipe"]["goal_tags"] and "lose_fat" in row["recipe"]["goal_tags"]) or row["goal_fit"] < 1 for row in fat_rows)
        print("PASS AC-11b/12b: lose_fat target 2194 kcal persists and recommendation changes by goal")

        page.goto(BASE + "/ui/recipe/1", wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        assert page.locator(".page-disclaimer:visible").is_visible()
        print("PASS AC-16a: recipe nutrition page also shows the disclaimer")

        assert errors == [], errors
        browser.close()
    print("ALL T-45 FITNESS ACCEPTANCE SMOKE CHECKS PASSED")


if __name__ == "__main__":
    main()
