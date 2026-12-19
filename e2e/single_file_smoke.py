# -*- coding: utf-8 -*-
"""Smoke-test the standalone single-file home demo (template + CSS + JS + storage)."""

from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import sync_playwright

from _support import ROOT
from _support import wait_for_function
DEMO = ROOT / "docs" / "11-home-dynamic-single-file.html"
from _support import SHOTS


def main():
    url = DEMO.as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_selector("#quickPrompts .prompt-chip")
        assert page.locator("#quickPrompts .prompt-chip").count() == 3
        assert page.locator("#rotatorCopy").inner_text().strip()
        first = page.locator("#rotatorCopy").inner_text()
        wait_for_function(page, "(prev) => document.getElementById('rotatorCopy').textContent !== prev", arg=first, timeout=9000)
        assert page.locator("#rotatorDots button").count() >= 2
        page.click(".mode-tab[data-mode='plan']")
        assert page.locator("#quickPrompts .prompt-chip").first.inner_text() == "安排今天的三餐"
        page.locator("#quickPrompts .prompt-chip").first.click()
        assert page.locator("#messageInput").input_value() == "帮我安排今天的健康饮食计划"
        print("PASS: single-file normal state, dynamic prompts, carousel and mode switch")

        page.click("#settingsButton")
        assert page.locator("#settingsView").is_visible()
        assert page.locator("#autoSpeakToggle").is_checked()
        page.locator("label.switch-row").click()
        assert not page.locator("#autoSpeakToggle").is_checked()
        assert page.evaluate("localStorage.getItem('fridgechef_auto_speak')") == "0"
        page.reload()
        page.click("#settingsButton")
        assert not page.locator("#autoSpeakToggle").is_checked()
        page.locator("#closeSettings").click()
        assert page.locator("#settingsView").is_hidden()
        print("PASS: single-file auto-read setting persists in localStorage")

        page.goto(url + "?state=empty")
        wait_for_function(page, "document.querySelector('#quickPrompts')?.textContent.includes('今天暂时没有推荐问法')")
        assert page.locator("#quickPrompts .prompt-chip").count() == 0
        assert page.locator("#rotator").is_hidden()
        page.goto(url + "?state=loading")
        page.wait_for_timeout(1100)
        assert page.locator("#quickPrompts").get_attribute("aria-busy") == "true"
        assert "正在准备今天的建议" in page.locator("#quickPrompts").inner_text()
        page.goto(url + "?state=error")
        page.wait_for_selector(".prompt-retry")
        assert "没有加载出来" in page.locator("#quickPrompts").inner_text()
        print("PASS: single-file loading, empty and error states")

        page.goto(url)
        page.wait_for_selector("#quickPrompts .prompt-chip")
        page.screenshot(path=str(SHOTS / "home-dynamic-single-file.png"), full_page=True)
        page.set_viewport_size({"width": 375, "height": 850})
        page.goto(url)
        page.wait_for_selector("#quickPrompts .prompt-chip")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.click("#settingsButton")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        print("PASS: single-file 375px has no horizontal overflow")
        assert errors == [], errors
        browser.close()
    print("ALL SINGLE-FILE DEMO CHECKS PASSED")


if __name__ == "__main__":
    main()
