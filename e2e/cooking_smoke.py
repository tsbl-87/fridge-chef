# -*- coding: utf-8 -*-
"""T-103 cooking companion: guide, question chip, 30-second timer, role status and mobile."""

import json
import time
import urllib.parse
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
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def main():
    username = "cook103" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    recipes = api("GET", "/api/recipes?query=" + urllib.parse.quote("蒜蓉菠菜"), token=token)
    recipe = next(r for r in recipes if r["title"] == "蒜蓉菠菜")
    recipe_id = recipe["id"]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 1000})
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)

        page.goto(f"{BASE}/ui/recipe/{recipe_id}", wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        page.wait_for_selector("#cookingGuide .cooking-timer-button")
        assert page.locator("#cookingStep option").count() == len(recipe["steps"])
        assert page.locator("#cookingQuick .cooking-question-chip").count() >= 4
        assert page.locator("#cookingSafety").inner_text().strip()

        timer_button = page.locator("#cookingGuide .cooking-timer-button").first
        timer_label = timer_button.inner_text()
        assert "30 秒" in timer_label
        timer_button.click()
        wait_for_function(page, "document.getElementById('cookingTimerStatus').textContent.includes('正在计时')")
        assert page.locator("#cookingTimerStatus").inner_text().startswith("第 1 步")

        page.locator("#cookingQuestion").fill("第1步要多久？")
        page.locator("#cookingAsk").click()
        page.wait_for_selector("#cookingAnswer:not([hidden])")
        assert "30 秒" in page.locator("#cookingAnswer").inner_text()
        wait_for_function(page, "document.getElementById('cookingTimerStatus').textContent.includes('计时结束')", timeout=40000)
        assert "第 1 步计时结束" in page.locator("#cookingTimerStatus").inner_text()
        page.screenshot(path=str(SHOTS / "health-cooking-companion.png"), full_page=True)
        print("PASS: recipe cooking guide, 30-second timer, text answer and visible timer completion")

        page.set_viewport_size({"width": 375, "height": 850})
        page.wait_for_timeout(200)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.locator("#cookingQuestion").fill("盐放多了怎么办？")
        page.locator("#cookingAsk").click()
        wait_for_function(page, "document.getElementById('cookingAnswer').textContent.includes('不要再加盐')")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        print("PASS: mobile 375px no horizontal overflow, salty-food fix answer available")

        assert errors == [], errors
        browser.close()
    print("ALL T-103 COOKING COMPANION CHECKS PASSED")


if __name__ == "__main__":
    main()
