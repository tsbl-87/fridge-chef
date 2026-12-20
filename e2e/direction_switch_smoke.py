# -*- coding: utf-8 -*-
"""T-172 首页「健身 / 普通 / 医疗健康」三方向切换：从已保存的普通模式出发，经过聊天规则切换。"""

from __future__ import annotations

import json
import time
import urllib.request

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import wait_for_function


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
    username = "dir" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    api("PUT", "/api/profile", {
        "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
        "activity_level": "moderate", "goal": "maintain", "fitness_goals": [],
    }, token)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1366, "height": 900})
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)
        page.goto(BASE + "/ui", wait_until="networkidle")
        page.wait_for_selector("#chatPanel:not([hidden])")
        wait_for_function(page, "document.querySelector('.mode-tab[data-direction=healthy]').getAttribute('aria-pressed') === 'true'")
        labels = page.locator(".mode-tab").all_inner_texts()
        assert labels == ["健身", "普通", "医疗健康"], labels
        assert page.locator("[data-chat-mode]").count() == 0
        print("PASS three direction tabs replace 对话/计划; healthy active")

        page.locator(".mode-tab[data-direction='fitness']").focus()
        page.keyboard.press("Enter")
        page.wait_for_selector("#fitnessGoalDialog[open]")
        assert page.locator(".message-row").count() == 0
        assert api("GET", "/api/profile/direction", token=token)["direction"] == "healthy"
        page.locator("#fitnessGoalDialog input[value='lose_fat']").check()
        page.select_option("#fitnessPrimaryGoal", "lose_fat")
        page.click("#fitnessGoalSave")
        wait_for_function(page, "document.querySelector('.mode-tab[data-direction=fitness]').getAttribute('aria-pressed') === 'true'")
        assert api("GET", "/api/profile/direction", token=token)["direction"] == "fitness"
        assert page.locator(".message-row").count() == 0
        wait_for_function(page, "document.getElementById('quickPrompts').innerText.includes('减脂怎么吃')")
        print("PASS fitness tab opens goal dialog; saving switches mode + dynamic quick prompts, no chat message")

        page.locator(".mode-tab[data-direction='healthy']").focus()
        page.keyboard.press("Space")
        wait_for_function(page, "document.querySelector('.mode-tab[data-direction=healthy]').getAttribute('aria-pressed') === 'true'")
        assert api("GET", "/api/profile/direction", token=token)["direction"] == "healthy"
        assert page.locator(".message-row").count() == 0
        wait_for_function(page, "document.getElementById('quickPrompts').innerText.includes('营养建议')")

        page.once("dialog", lambda dialog: dialog.accept())
        page.click(".mode-tab[data-direction='medical']")
        wait_for_function(page, "document.querySelector('.mode-tab[data-direction=medical]').getAttribute('aria-pressed') === 'true'")
        assert api("GET", "/api/profile/direction", token=token)["direction"] == "medical"
        assert page.locator(".message-row").count() == 0
        wait_for_function(page, "document.getElementById('quickPrompts').innerText.includes('清淡怎么吃')")
        assert not errors, errors
        print("PASS healthy/medical switch through API with keyboard activation; no chat messages; advice refreshes")
        browser.close()


if __name__ == "__main__":
    main()
