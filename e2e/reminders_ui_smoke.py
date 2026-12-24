# -*- coding: utf-8 -*-
"""健康总览页显示到点提醒，并可手动标记提醒已读（冰箱临期功能已删除）。"""

from __future__ import annotations

import datetime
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
    username = "remind" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    now = datetime.datetime.now(datetime.UTC)
    api("POST", "/api/reminders", {
        "text": "今晚记得喝水",
        "remind_at": (now - datetime.timedelta(minutes=5)).isoformat(),
    }, token)
    before = api("GET", "/api/reminders?limit=20", token=token)
    assert len(before["due"]) == 1, before

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 1000})
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.add_init_script(f"localStorage.setItem('fridgechef_token', {token!r});")
        page.goto(BASE + "/ui/progress", wait_until="networkidle")
        page.wait_for_selector("#progressPage:not([hidden])")
        page.wait_for_selector("#reminderCard:not([hidden])")
        wait_for_function(page, "document.getElementById('reminderCard').innerText.includes('今晚记得喝水')")
        card_text = page.locator("#reminderCard").inner_text()
        assert "到点提醒" in card_text
        assert "今晚记得喝水" in card_text
        assert "冰箱" not in card_text
        assert page.locator("#reminderExpiringList").count() == 0
        assert page.locator("#reminderDueList .reminder-item").count() == 1
        assert page.locator("#reminderDueList .reminder-done-button").get_attribute("aria-label") == (
            "把提醒标记为已读：今晚记得喝水"
        )
        page.get_by_role("button", name="把提醒标记为已读：今晚记得喝水").click()
        wait_for_function(page, "document.querySelectorAll('#reminderDueList .reminder-item').length === 0")
        wait_for_function(page, "document.getElementById('reminderCard').hidden === true")
        after = api("GET", "/api/reminders?limit=20", token=token)
        assert after["due"] == [], after
        assert not errors, errors
        print("PASS: due reminder is visible and can be marked read; no fridge expiry block")
        browser.close()


if __name__ == "__main__":
    main()
