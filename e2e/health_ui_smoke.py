# -*- coding: utf-8 -*-
"""Health-manager chat home redesign: screenshot + interaction + responsive smoke."""

import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import ROOT
from _support import SHOTS


def main():
    username = "healthui" + str(int(time.time() * 1000))[-8:]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1708, "height": 961}, device_scale_factor=1)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE + "/ui", wait_until="networkidle")
        page.wait_for_selector("#authPanel:not([hidden])")
        assert not page.locator("#appSidebar").is_visible()
        assert page.locator("html").get_attribute("lang") == "zh-CN"

        page.click("#registerTab")
        page.fill("#username", username)
        page.fill("#password", "secret123")
        page.click("#authSubmit")
        page.wait_for_selector("#chatPanel:not([hidden])")
        page.wait_for_selector("#userBox:not([hidden])")
        page.wait_for_selector("#appSidebar", state="visible")
        page.wait_for_timeout(600)

        assert page.evaluate("document.body.classList.contains('is-authenticated')")
        assert page.locator("#authPanel").is_hidden()
        assert page.locator("#messages").is_hidden()
        assert page.locator("#chatHeading").inner_text() == "今天，怎么吃更合适？"
        assert page.locator("#chatPanel .composer").is_visible()
        assert page.locator("#messageInput").get_attribute("placeholder") == "说说今天吃了什么，或现在想吃什么…"
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

        rects = page.evaluate("""() => {
          const box = (sel) => { const r = document.querySelector(sel).getBoundingClientRect(); return {x:r.x,y:r.y,w:r.width,h:r.height}; };
          return {sidebar:box('.app-sidebar'), topbar:box('.topbar'), heading:box('#chatHeading'), mode:box('.mode-switch'), composer:box('.composer'), chips:box('.quick-prompts')};
        }""")
        print(json.dumps(rects, ensure_ascii=False))
        assert 230 <= rects["sidebar"]["w"] <= 270
        assert rects["heading"]["y"] > 220
        assert page.locator("#chatPanel .quick-prompts .prompt-chip:visible").count() == 3
        assert page.locator("#appSidebar a[href='/ui/progress']").is_visible()
        assert page.locator("#appSidebar a[href='/ui/favorites']").is_visible()
        assert page.locator("#topbarNewChatBtn").is_visible()
        assert page.locator("#logoutBtn").is_visible()

        page.screenshot(path=str(SHOTS / "health-home-redesigned.png"), full_page=True)
        print("PASS: desktop sidebar home screenshot and geometry")

        page.click(".mode-tab[data-chat-mode='plan']")
        assert page.locator(".mode-tab[data-chat-mode='plan']").get_attribute("aria-pressed") == "true"
        assert page.locator(".quick-prompts .prompt-chip:visible").count() == 3
        assert "目标" in page.locator("#messageInput").get_attribute("placeholder")
        page.locator(".quick-prompts .prompt-chip:visible").first.click()
        assert page.locator("#messageInput").input_value() == "帮我安排今天的健康饮食计划"
        page.fill("#messageInput", "")
        page.click(".mode-tab[data-chat-mode='chat']")
        assert page.locator("#messageInput").get_attribute("placeholder") == "说说今天吃了什么，或现在想吃什么…"
        print("PASS: chat/plan switch changes helper copy and prompt chips")

        page.locator("#appSidebar [data-prompt='我的冰箱里现在有什么？']").click()
        assert page.locator("#messageInput").input_value() == "我的冰箱里现在有什么？"
        page.fill("#messageInput", "")
        assert page.locator("#appSidebar details.sidebar-more summary").get_attribute("aria-expanded") is None
        page.locator("#appSidebar details.sidebar-more summary").click()
        assert page.locator("#appSidebar a[href='/ui/profile']").is_visible()
        assert page.locator("#appSidebar a[href='/ui/recipe/1']").is_visible()
        print("PASS: sidebar prompt and more-tools disclosure work")

        page.set_viewport_size({"width": 375, "height": 850})
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#chatPanel:not([hidden])")
        page.wait_for_timeout(300)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert page.locator("#sidebarToggleBtn").is_visible()
        assert page.locator("#appSidebar").evaluate("(el) => getComputedStyle(el).transform !== 'none'")
        page.click("#sidebarToggleBtn")
        assert page.evaluate("document.body.classList.contains('sidebar-open')")
        assert page.locator("#sidebarToggleBtn").get_attribute("aria-expanded") == "true"
        assert page.locator("#sidebarBackdrop").is_visible()
        page.wait_for_timeout(250)
        side_box = page.locator("#appSidebar").bounding_box()
        assert side_box and side_box["x"] >= -1
        page.screenshot(path=str(SHOTS / "health-home-mobile-menu.png"), full_page=True)
        page.keyboard.press("Escape")
        assert not page.evaluate("document.body.classList.contains('sidebar-open')")
        assert page.locator("#sidebarToggleBtn").get_attribute("aria-expanded") == "false"
        page.wait_for_timeout(300)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.screenshot(path=str(SHOTS / "health-home-mobile.png"), full_page=True)
        print("PASS: 375px layout, mobile navigation sheet, Escape close, no overflow")

        for width, height in ((768, 1024), (1024, 768), (1280, 900)):
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(150)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), width
        print("PASS: 768/1024/1280 widths have no horizontal overflow")

        assert errors == [], errors
        browser.close()
    print("ALL HEALTH HOME UI CHECKS PASSED")


if __name__ == "__main__":
    main()
