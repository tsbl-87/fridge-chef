"""T-184：聊天历史里的助手消息可点「有帮助 / 没帮助」，反馈真实落到后端统计。"""

from __future__ import annotations

import datetime
import json
import os
import sqlite3
import time
import urllib.request
from pathlib import Path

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
    username = "fbui" + str(int(time.time() * 1000))[-8:]
    registered = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})
    token = registered["access_token"]
    user_id = int(registered["user"]["id"])

    db_path = Path(os.environ["DATABASE_URL"].removeprefix("sqlite:///"))
    now = datetime.datetime.now(datetime.UTC).isoformat(sep=" ")
    connection = sqlite3.connect(db_path)
    try:
        cursor = connection.execute(
            "INSERT INTO chat_message (user_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (user_id, "assistant", "今天可以试试番茄炒蛋，酸甜开胃。", now),
        )
        message_id = cursor.lastrowid
        connection.commit()
    finally:
        connection.close()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 1000})
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("dialog", lambda dialog: dialog.accept("事实不准"))
        page.add_init_script(f"localStorage.setItem('fridgechef_token', {token!r});")
        page.goto(BASE + "/ui", wait_until="networkidle")
        page.wait_for_selector("#chatPanel:not([hidden])")
        feedback = page.locator(".message-feedback").first
        feedback.wait_for(state="visible")
        assert feedback.get_attribute("aria-label") == "这条回答有帮助吗"
        up = feedback.get_by_role("button", name="有帮助")
        down = feedback.get_by_role("button", name="没帮助")
        assert up.is_visible() and down.is_visible()
        up_box = up.bounding_box()
        down_box = down.bounding_box()
        assert up_box and up_box["height"] >= 44 and down_box and down_box["height"] >= 44
        down.click()
        wait_for_function(
            page,
            "document.querySelector('.message-feedback .feedback-status').textContent.includes('已记下')",
        )
        assert page.get_by_role("button", name="没帮助").get_attribute("aria-pressed") == "true"
        assert page.get_by_role("button", name="有帮助").is_disabled()

        summary = api("GET", "/api/feedback/summary", token=token)
        assert summary == {"helpful": 0, "unhelpful": 1, "total": 1}, summary
        audit = api("GET", "/api/me/audit-log", token=token)
        events = audit.get("events", [])
        found = next(
            (event for event in events if event.get("action") == "feedback.unhelpful"), None
        )
        assert found is not None and str(message_id) in json.dumps(found), found
        assert json.loads(found.get("detail") or "{}").get("reason") == "事实不准", found
        assert not errors, errors
        print("PASS: assistant history renders feedback buttons and stores linked unhelpful signal")
        browser.close()


if __name__ == "__main__":
    main()
