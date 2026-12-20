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
        assert rects["heading"]["y"] > 80
        # Doubao-style reading order: the recommendation list sits before the composer.
        assert rects["chips"]["y"] < rects["composer"]["y"]
        assert page.locator("#chatPanel .quick-prompts .prompt-chip:visible").count() == 3
        assert page.locator("#appSidebar a[href='/ui/progress']").is_visible()
        assert page.locator("#appSidebar a[href='/ui/favorites']").is_visible()
        assert page.locator("#topbarNewChatBtn").is_visible()
        assert page.locator("#logoutBtn").is_visible()

        page.screenshot(path=str(SHOTS / "health-home-redesigned.png"), full_page=True)
        print("PASS: desktop sidebar home screenshot and geometry")

        assert page.locator(".mode-tab").count() == 3
        labels = page.locator(".mode-tab").all_inner_texts()
        assert labels == ["健身", "普通", "医疗健康"], labels
        assert page.locator(".mode-tab[data-direction='healthy']").get_attribute("aria-pressed") == "true"
        assert page.locator(".quick-prompts .prompt-chip:visible").count() == 3
        print("PASS: direction switch shows 健身/普通/医疗健康 (default 普通)")

        def fast_chat(route):
            if route.request.method != "POST":
                route.continue_()
                return
            reply = "已收到快捷问法，正在为你查看冰箱。"
            body = "".join(
                "data: " + json.dumps(item, ensure_ascii=False) + "\n\n"
                for item in (
                    {"type": "delta", "content": reply},
                    {"type": "final", "content": reply, "message_id": None},
                )
            ) + "data: [DONE]\n\n"
            route.fulfill(status=200, content_type="text/event-stream", body=body)

        page.route("**/api/chat", fast_chat)
        page.locator("#appSidebar [data-prompt='我的冰箱里现在有什么？']").click()
        page.wait_for_selector(".message-row.is-user")
        assert page.locator(".message-row.is-user").last.inner_text().endswith("我的冰箱里现在有什么？")
        page.wait_for_function("document.querySelector('.message-row.is-assistant p').innerText.includes('已收到快捷问法')")
        assert page.locator("#chatPanel").evaluate("(el) => el.classList.contains('is-chatting')")
        assert page.locator("#chatHeading").is_hidden()
        assert page.locator("#conversationHead").is_visible()
        bubble_style = page.locator(".message-row.is-assistant .message-bubble").evaluate(
            "(el) => { const s = getComputedStyle(el); return { bg: s.backgroundColor, border: s.borderTopWidth }; }"
        )
        assert bubble_style == {"bg": "rgba(0, 0, 0, 0)", "border": "0px"}, bubble_style
        assert page.locator(".message-role").first.evaluate("(el) => getComputedStyle(el).display") == "none"
        assert page.locator("#messageInput").input_value() == ""
        print("PASS: sidebar prompt click sends the message directly (not just filling the input)")
        assert page.locator("#appSidebar .sidebar-more").count() == 0
        assert "更多工具" not in page.locator("#appSidebar").inner_text()
        print("PASS: sidebar prompt works and 更多工具 entry is removed")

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
