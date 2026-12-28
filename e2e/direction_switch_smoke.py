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
    api("POST", "/api/profile/direction", {"direction": "fitness"}, token)
    api("PUT", "/api/profile", {
        "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
        "activity_level": "moderate", "goal": "maintain", "fitness_goals": [],
    }, token)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1366, "height": 900})
        page = context.new_page()
        errors: list[str] = []
        dialogs: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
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
        wait_for_function(page, "document.querySelector('.mode-tab[data-direction=fitness]').getAttribute('aria-pressed') === 'true'")
        state = api("GET", "/api/profile/direction", token=token)
        assert state["direction"] == "fitness" and state["fitness_goals"] == []
        assert page.locator(".message-row").count() == 0
        assert page.locator("dialog").count() == 0 and not dialogs
        wait_for_function(page, "document.getElementById('modeStatus').innerText.includes('已切换到健身模式')")
        wait_for_function(page, "document.querySelector('.empty-note')?.innerText.includes('健身模式已开启')")
        assert page.locator(".empty-note").is_visible()
        assert page.locator("#messageInput").is_visible()
        print("PASS fitness tab switches with visible mode guide, no dialog; goals stay empty for later")

        page.locator(".mode-tab[data-direction='healthy']").focus()
        page.keyboard.press("Space")
        wait_for_function(page, "document.querySelector('.mode-tab[data-direction=healthy]').getAttribute('aria-pressed') === 'true'")
        assert api("GET", "/api/profile/direction", token=token)["direction"] == "healthy"
        assert page.locator(".message-row").count() == 0
        wait_for_function(page, "document.getElementById('quickPrompts').innerText.includes('营养建议')")

        page.click(".mode-tab[data-direction='medical']")
        wait_for_function(page, "document.querySelector('.mode-tab[data-direction=medical]').getAttribute('aria-pressed') === 'true'")
        assert api("GET", "/api/profile/direction", token=token)["direction"] == "medical"
        assert page.locator(".message-row").count() == 0
        assert not dialogs
        wait_for_function(page, "document.getElementById('quickPrompts').innerText.includes('清淡怎么吃')")
        assert "医疗健康模式已开启" in page.locator(".empty-note").inner_text()
        assert "普通模式已开启" not in page.locator(".empty-note").inner_text()
        assert not errors, errors
        print("PASS healthy/medical switch through API with keyboard activation; no chat messages; advice refreshes")
        browser.close()


if __name__ == "__main__":
    main()
