# -*- coding: utf-8 -*-
"""T-180：只用键盘走一遍主流程（登录 → 选健身 → 回复目标 → 切换成功）。

不注入 token、不用 page.click。注册和健康档案预置走 API，浏览器里从登录页开始。
"""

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


def tab_to(page, selector: str, max_steps: int = 200) -> None:
    for _ in range(max_steps):
        page.keyboard.press("Tab")
        if page.evaluate(
            "(selector) => document.activeElement === document.querySelector(selector)",
            selector,
        ):
            return
    raise AssertionError(f"Tab 没有到达 {selector}")


def main() -> None:
    username = "kbd" + str(int(time.time() * 1000))[-8:]
    registered = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})
    token = registered["access_token"]
    api("PUT", "/api/profile", {
        "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
        "activity_level": "moderate", "goal": "maintain", "fitness_goals": [],
    }, token)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(BASE + "/ui", wait_until="networkidle")
        page.wait_for_selector("#authPanel:not([hidden])")

        tab_to(page, "#username")
        page.keyboard.type(username)
        tab_to(page, "#password")
        page.keyboard.type("secret123")
        tab_to(page, "#authSubmit")
        page.keyboard.press("Enter")
        page.wait_for_selector("#chatPanel:not([hidden])")
        page.wait_for_selector("#userBox:not([hidden])")
        assert page.locator("#userName").inner_text() == username
        print("PASS keyboard login: Tab -> type username/password -> Enter")

        tab_to(page, ".mode-tab[data-direction='fitness']")
        page.keyboard.press("Enter")
        wait_for_function(page, "document.getElementById('chatStatus').textContent === '回复完成。'")
        assert api("GET", "/api/profile", token=token)["profile"]["direction"] == "healthy"

        wait_for_function(page, "document.activeElement && document.activeElement.id === 'messageInput'")
        page.keyboard.type("减脂，主目标减脂")
        page.keyboard.press("Enter")
        wait_for_function(
            page,
            "document.querySelector('.mode-tab[data-direction=fitness]').getAttribute('aria-pressed') === 'true'",
        )
        assert api("GET", "/api/profile", token=token)["profile"]["direction"] == "fitness"
        assert not errors, errors
        print("PASS keyboard direction flow: fitness tab Enter -> type goal -> Enter -> active fitness")
        browser.close()


if __name__ == "__main__":
    main()
