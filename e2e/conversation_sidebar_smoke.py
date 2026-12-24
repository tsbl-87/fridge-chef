# -*- coding: utf-8 -*-
"""Sidebar conversations: auto title from the first user question, click to switch, inline rename."""

from __future__ import annotations

import time

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import SHOTS
from _support import wait_for_function


def main() -> None:
    username = "convui" + str(int(time.time() * 1000))[-8:]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 920})
        errors: list[str] = []
        dialogs: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))

        page.goto(BASE + "/ui", wait_until="networkidle")
        page.wait_for_selector("#authPanel:not([hidden])")
        page.click("#registerTab")
        page.fill("#username", username)
        page.fill("#password", "secret123")
        page.click("#authSubmit")
        page.wait_for_selector("#chatPanel:not([hidden])")
        page.wait_for_selector(".quick-prompts .prompt-chip:visible")
        wait_for_function(page, "document.getElementById('conversationNav').hidden === true")
        menu_before = page.locator("#appSidebar a.side-item").count()
        assert page.locator(".conversation-row").count() == 0
        print("PASS: new user has no conversation rows; original sidebar menu stays intact")

        # First user message creates a conversation and auto-names it after that question.
        page.fill("#messageInput", "你好")
        page.click("#sendBtn")
        page.wait_for_selector(".conversation-row")
        wait_for_function(
            page,
            "document.querySelector('.conversation-title')?.textContent.trim() === '你好'",
            timeout=120000,
        )
        wait_for_function(page, "!document.getElementById('sendBtn').disabled")
        assert page.locator(".conversation-title").first.inner_text() == "你好"
        assert page.locator(".conversation-row.is-active").count() == 1
        assert page.locator("#conversationTitle").inner_text() == "你好"
        assert page.locator(".mode-switch").is_hidden()
        assert page.evaluate(
            """() => {
              const nav = document.getElementById('conversationNav');
              const lastFunction = document.querySelector('#appSidebar a.side-item[href="/ui/favorites"]');
              return !!(lastFunction.compareDocumentPosition(nav) & Node.DOCUMENT_POSITION_FOLLOWING);
            }"""
        ), "conversation list should sit below the sidebar function links"
        print("PASS: first message auto-titles the conversation and marks it active")

        # New chat starts a fresh draft, does not delete the previous conversation, and asks no dialog.
        page.click("#topbarNewChatBtn")
        wait_for_function(page, "document.querySelectorAll('.conversation-row').length === 1")
        assert page.locator(".message-row").count() == 0
        assert page.locator(".conversation-row.is-active").count() == 0
        assert page.locator(".mode-switch").is_visible()
        assert dialogs == [], dialogs
        print("PASS: new chat keeps the old conversation and opens a fresh draft without confirm")

        page.fill("#messageInput", "再见")
        page.click("#sendBtn")
        wait_for_function(page, "document.querySelectorAll('.conversation-row').length === 2", timeout=30000)
        wait_for_function(
            page,
            "document.querySelector('.conversation-row.is-active .conversation-title')?.textContent.trim() === '再见'",
            timeout=120000,
        )
        wait_for_function(page, "!document.getElementById('sendBtn').disabled")
        titles = page.locator(".conversation-title").all_inner_texts()
        assert titles == ["再见", "你好"], titles
        print("PASS: second conversation gets its own auto title and is sorted first")

        # Click the older conversation -> it loads only its messages and updates header/tab state.
        page.locator(".conversation-row", has_text="你好").locator(".conversation-open").click()
        wait_for_function(
            page,
            "document.querySelector('#conversationTitle').textContent.trim() === '你好'",
        )
        wait_for_function(page, "document.querySelectorAll('.message-row.is-user').length === 1")
        assert page.locator(".message-row.is-user").first.inner_text().endswith("你好")
        assert page.locator(".conversation-row.is-active .conversation-title").inner_text() == "你好"
        assert page.locator(".mode-switch").is_hidden()
        print("PASS: clicking a conversation switches to its isolated history and title")

        # Inline rename: pencil -> input -> Enter; sidebar + header update.
        row = page.locator(".conversation-row", has_text="你好")
        row.locator(".conversation-rename").click()
        input_box = page.locator(".conversation-rename-input")
        input_box.fill("我的问候")
        input_box.press("Enter")
        wait_for_function(
            page,
            "document.querySelector('.conversation-row.is-active .conversation-title')?.textContent.trim() === '我的问候'",
        )
        assert page.locator("#conversationTitle").inner_text() == "我的问候"
        assert "我的问候" not in page.locator(".conversation-row", has_text="再见").inner_text()
        print("PASS: inline rename updates the sidebar and active conversation title")

        # Escape cancels rename without changing title.
        page.locator(".conversation-row", has_text="我的问候").locator(".conversation-rename").click()
        cancel_box = page.locator(".conversation-rename-input")
        cancel_box.fill("不应保存")
        cancel_box.press("Escape")
        wait_for_function(page, "document.querySelector('.conversation-title') !== null")
        assert page.locator(".conversation-rename-input").count() == 0
        assert page.locator(".conversation-row", has_text="不应保存").count() == 0
        assert page.locator(".conversation-row", has_text="我的问候").count() == 1
        print("PASS: Escape cancels an in-progress rename")

        page.screenshot(path=str(SHOTS / "conversation-sidebar.png"))
        # Reload: both titles persist; original menu links are unchanged.
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#chatPanel:not([hidden])")
        page.wait_for_selector(".conversation-row")
        assert page.locator(".conversation-title").all_inner_texts() == ["再见", "我的问候"]
        assert page.locator("#appSidebar a.side-item").count() == menu_before
        # Newest ("再见") is selected on reload; switch to the renamed one and verify its history.
        page.locator(".conversation-row", has_text="我的问候").locator(".conversation-open").click()
        wait_for_function(
            page,
            "document.querySelector('#conversationTitle').textContent.trim() === '我的问候'",
        )
        assert page.locator(".message-row.is-user").first.inner_text().endswith("你好")
        print("PASS: rename + conversations persist after reload; original menu count unchanged")

        assert errors == [], errors
        assert dialogs == [], dialogs
        browser.close()
    print("ALL CONVERSATION SIDEBAR CHECKS PASSED")


if __name__ == "__main__":
    main()
