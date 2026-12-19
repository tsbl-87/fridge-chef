# -*- coding: utf-8 -*-
"""Medical health mode UI smoke: read-only summary, target label, safe copy."""
import json

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import WS
PROFILE = {
    "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
    "activity_level": "moderate", "target_weight_kg": 75,
    "goal": "maintain", "fitness_goals": [], "direction": "medical",
    "taste_prefs": [], "allergens": [],
    "daily_calorie_target": 2594, "protein_target_g": 84,
}
TARGETS = {
    "bmr": 1673.75, "tdee": 2594.31, "calorie_target_kcal": 2594,
    "protein_target_g": 84, "mode": "maintain", "mode_label": "保持",
    "mode_adjust_kcal": 0, "adjusted_to_safety_floor": False,
    "notes": ["按 Mifflin-St Jeor 估算，仅供参考，不构成医疗建议。"],
}


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("localStorage.setItem('fridgechef_token', 'fake-med-token');")
        page.route(
            "**/api/profile",
            lambda route: route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({"profile": PROFILE, "targets": TARGETS}, ensure_ascii=False),
            ),
        )
        page.goto(BASE + "/ui/profile", wait_until="networkidle")
        page.wait_for_selector("#profilePage:not([hidden])")
        assert page.locator("#goalSummary").inner_text() == "医疗健康"
        detail = page.locator("#goalSummaryDetail").inner_text()
        assert "不诊断" in detail and "不能替代医生" in detail
        assert page.locator("#targetMode").inner_text() == "医疗健康：按 TDEE 估算"
        assert page.locator("#calorieTarget").inner_text() == "2,594"
        assert page.locator('input[name="direction"]').count() == 0
        assert page.locator('input[name="fitness_goals"]').count() == 0
        assert page.locator("#primaryGoal").count() == 0
        assert "prompt=" in page.locator(".goal-change-link").get_attribute("href")
        page.screenshot(path=WS + r"\profile_medical.png", full_page=True)
        assert errors == [], errors
        browser.close()
    print("MEDICAL MODE UI SMOKE PASSED")


if __name__ == "__main__":
    main()
