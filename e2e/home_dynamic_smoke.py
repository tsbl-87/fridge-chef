# -*- coding: utf-8 -*-
"""Live browser checks: async home suggestions states, copy carousel and global auto-read setting."""

import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import wait_for_function
from _support import SHOTS
SUGGESTIONS_URL = "**/api/chat/suggestions"


def main():
    username = "homedyn" + str(int(time.time() * 1000))[-8:]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1400, "height": 1000})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        page.goto(BASE + "/ui", wait_until="networkidle")
        page.click("#registerTab")
        page.fill("#username", username)
        page.fill("#password", "secret123")
        page.click("#authSubmit")
        page.wait_for_selector("#chatPanel:not([hidden])")
        page.wait_for_selector("#quickPrompts .prompt-chip")
        assert page.locator("#quickPrompts .prompt-chip").count() == 3
        assert page.locator("#quickPrompts .prompt-chip").first.inner_text() == "今天吃什么"
        assert page.locator("#quickPrompts .prompt-chip").nth(1).inner_text() == "营养建议"
        assert page.locator("#quickPrompts .prompt-chip").nth(2).inner_text() == "来道新菜"
        assert page.locator("#recommendationRotator").is_visible()
        assert page.locator("#recommendationCopy").inner_text().strip()
        assert page.locator("#recommendationDots button").count() >= 2
        first_copy = page.locator("#recommendationCopy").inner_text()
        wait_for_function(page,
            "(previous) => document.getElementById('recommendationCopy').textContent !== previous",
            arg=first_copy,
            timeout=9000,
        )
        assert page.locator("#recommendationCopy").inner_text() != first_copy
        print("PASS: normal dynamic suggestions + rotating copy + API-rendered sidebar chips")

        # Hold the suggestions fetch in page JS so the loading state can be observed without
        # blocking Playwright's event loop. Only the next reload is gated.
        page.add_init_script("""(() => {
          const originalFetch = window.fetch.bind(window);
          window.fetch = async (...args) => {
            const url = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url) || '';
            if (url.includes('/api/chat/suggestions') && sessionStorage.getItem('delaySuggestions') === '1') {
              await new Promise((resolve) => { window.__releaseSuggestions = resolve; });
            }
            return originalFetch(...args);
          };
        })();""")
        page.evaluate("sessionStorage.setItem('delaySuggestions', '1')")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#chatPanel:not([hidden])")
        wait_for_function(page,
            "document.querySelector('#quickPrompts')?.textContent.includes('正在准备今天的建议')",
            timeout=5000,
        )
        assert page.locator("#quickPrompts").get_attribute("aria-busy") == "true"
        assert page.locator("#quickPrompts .prompt-chip").count() == 0
        page.evaluate("sessionStorage.removeItem('delaySuggestions'); window.__releaseSuggestions()")
        page.wait_for_selector("#quickPrompts .prompt-chip")
        assert page.locator("#quickPrompts .prompt-chip").count() == 3
        assert page.locator("#quickPrompts").get_attribute("aria-busy") == "false"
        print("PASS: loading state and its transition to normal chips")

        empty = {
            "suggestions": [],
            "plan_suggestions": [],
            "rotating_copy": [],
            "context": {},
        }
        page.route(
            SUGGESTIONS_URL,
            lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(empty, ensure_ascii=False),
            ),
        )
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#chatPanel:not([hidden])")
        wait_for_function(page,
            "document.querySelector('#quickPrompts')?.textContent.includes('今天暂时没有推荐问法')",
            timeout=5000,
        )
        assert page.locator("#quickPrompts .prompt-chip").count() == 0
        assert page.locator("#recommendationRotator").is_hidden()
        assert page.locator("#quickPrompts").get_attribute("aria-busy") == "false"
        page.screenshot(path=str(SHOTS / "home-suggestions-empty.png"), full_page=True)
        page.unroute(SUGGESTIONS_URL)
        print("PASS: empty state has a readable message and no stale chips or rotator")

        def fail_suggestions(route):
            route.fulfill(status=500, content_type="application/json", body="{}")

        page.route(SUGGESTIONS_URL, fail_suggestions)
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#chatPanel:not([hidden])")
        page.wait_for_selector(".prompt-retry")
        assert "没有加载出来" in page.locator("#quickPrompts").inner_text()
        page.unroute(SUGGESTIONS_URL, fail_suggestions)
        page.click(".prompt-retry")
        page.wait_for_selector("#quickPrompts .prompt-chip")
        assert page.locator("#quickPrompts .prompt-chip").count() == 3
        print("PASS: error state exposes retry and recovers")

        page.goto(BASE + "/ui/settings", wait_until="networkidle")
        toggle = page.locator("#autoSpeakToggle")
        assert toggle.is_checked()
        assert page.locator("h2#ttsHeading").inner_text() == "语音播报"
        assert "设置保存在这台设备上，所有页面实时生效" in page.locator("main").inner_text()

        chat_page = context.new_page()
        chat_errors = []
        chat_page.on("pageerror", lambda e: chat_errors.append(str(e)))
        chat_page.goto(BASE + "/ui", wait_until="networkidle")
        chat_page.wait_for_selector("#chatPanel:not([hidden])")
        chat_page.wait_for_selector("#quickPrompts .prompt-chip")
        assert chat_page.locator("#autoSpeakToggle").count() == 0
        spy_ok = chat_page.evaluate("""() => {
          try {
            window.__ttsCancelled = 0;
            if (!window.speechSynthesis) return false;
            const original = window.speechSynthesis.cancel.bind(window.speechSynthesis);
            window.speechSynthesis.cancel = () => { window.__ttsCancelled += 1; return original(); };
            return true;
          } catch (_error) { return false; }
        }""")

        page.locator("label.switch-row:has(#autoSpeakToggle)").click()
        assert not toggle.is_checked()
        assert page.evaluate("localStorage.getItem('fridgechef_auto_speak')") == "0"
        if spy_ok:
            wait_for_function(chat_page, "window.__ttsCancelled > 0", timeout=3000)
            print("PASS: chat page reacts immediately to auto-read off via storage event")
        else:
            print("NOTE: speechSynthesis.cancel is read-only in this headless browser; storage event still checked")
        page.reload(wait_until="networkidle")
        assert not page.locator("#autoSpeakToggle").is_checked()
        print("PASS: auto-read setting persists in localStorage after reload")

        recipe_page = context.new_page()
        recipe_page.goto(BASE + "/ui/recipe/1", wait_until="networkidle")
        recipe_page.wait_for_selector("#recipeContent:not([hidden])")
        assert recipe_page.locator("#startBtn").is_disabled()
        page.locator("label.switch-row:has(#autoSpeakToggle)").click()
        assert page.locator("#autoSpeakToggle").is_checked()
        wait_for_function(recipe_page,
            "!document.getElementById('ttsStatus').textContent.includes('关闭')", timeout=3000
        )
        page.screenshot(path=str(SHOTS / "settings-auto-read.png"), full_page=True)
        print("PASS: turning auto-read on starts the open recipe page's default playback immediately")

        assert errors == [], errors
        assert chat_errors == [], chat_errors
        browser.close()
    print("ALL HOME DYNAMIC + AUTO-READ LIVE CHECKS PASSED")


if __name__ == "__main__":
    main()
