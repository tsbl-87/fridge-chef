# -*- coding: utf-8 -*-
"""Chat layout contract: initial mode tabs, hide after first user message, pinned composer, transcript-only scroll."""

import json
import time

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import SHOTS
from _support import wait_for_function


def _geom(page):
    return page.evaluate(
        """() => {
          const box = (sel) => {
            const el = document.querySelector(sel);
            if (!el) return null;
            const r = el.getBoundingClientRect();
            const s = getComputedStyle(el);
            return {x:r.x, y:r.y, w:r.width, h:r.height, bottom:r.bottom,
                    display:s.display, visibility:s.visibility, overflowY:s.overflowY,
                    clientHeight:el.clientHeight, scrollHeight:el.scrollHeight, scrollTop:el.scrollTop};
          };
          return {vw: innerWidth, vh: innerHeight, scrollY: window.scrollY,
                  docH: document.documentElement.scrollHeight,
                  docW: document.documentElement.scrollWidth,
                  mode: box('.mode-switch'), composer: box('.composer'),
                  options: box('.chat-options'), voiceStatus: box('#voiceStatus'),
                  messages: box('#messages'), quick: box('#quickPrompts')};
        }"""
    )


def _assert_composer_bottom(g, label):
    assert g["composer"] and g["composer"]["display"] != "none", label
    options = g["options"]
    assert options and options["display"] != "none", label
    # 语音快问/停止朗读位于输入框下方，整个底部控件组贴屏、10px 呼吸空间。
    assert options["y"] >= g["composer"]["bottom"] - 1, (label, options, g["composer"])
    assert options["bottom"] <= g["vh"] + 1, (label, options, g["vh"])
    assert g["voiceStatus"]["bottom"] <= g["vh"] + 1, (label, g["voiceStatus"], g["vh"])
    assert g["voiceStatus"]["bottom"] >= g["vh"] - 20, (label, g["voiceStatus"], g["vh"])
    assert g["scrollY"] == 0 and g["docH"] <= g["vh"] + 1, (label, g["scrollY"], g["docH"], g["vh"])


def _send(page, text):
    page.fill("#messageInput", text)
    page.click("#sendBtn")


def main():
    username = "chatlayout" + str(int(time.time() * 1000))[-8:]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        page.goto(BASE + "/ui", wait_until="networkidle")
        page.wait_for_selector("#authPanel:not([hidden])")
        page.click("#registerTab")
        page.fill("#username", username)
        page.fill("#password", "secret123")
        page.click("#authSubmit")
        page.wait_for_selector("#chatPanel:not([hidden])")
        page.wait_for_selector(".quick-prompts .prompt-chip:visible")
        page.wait_for_timeout(250)

        # Initial homepage: the three mode tabs are visible and composer sits at the viewport bottom.
        assert page.locator(".mode-switch").is_visible()
        assert page.locator(".mode-tab").all_inner_texts() == ["健身", "普通", "医疗健康"]
        assert page.locator("#messages").is_hidden()
        g0 = _geom(page)
        assert g0["mode"]["display"] != "none"
        _assert_composer_bottom(g0, "initial")
        assert g0["quick"]["y"] < g0["composer"]["y"]
        page.screenshot(path=str(SHOTS / "chat-layout-initial.png"))
        print("PASS: initial shows mode tabs, composer and 语音快问 below it, bottom group pinned to viewport")

        reply = "已收到第 N 条消息。这是一段用于撑高消息区的回复。\n" + ("营养搭配要按目标与忌口来，卡片会显示热量和蛋白质。" * 5)
        counter = {"n": 0}

        def fast_chat(route):
            if route.request.method != "POST":
                route.continue_()
                return
            counter["n"] += 1
            content = reply.replace("第 N 条", f"第 {counter['n']} 条")
            body = "".join(
                "data: " + json.dumps(item, ensure_ascii=False) + "\n\n"
                for item in (
                    {"type": "delta", "content": content},
                    {"type": "final", "content": content, "message_id": None},
                )
            ) + "data: [DONE]\n\n"
            route.fulfill(status=200, content_type="text/event-stream", body=body)

        page.route("**/api/chat", fast_chat)

        # First user message hides the three mode tabs; composer stays pinned and visible.
        _send(page, "第一条：帮我安排今天的午饭")
        page.wait_for_selector(".message-row.is-user")
        wait_for_function(page, "document.querySelectorAll('.message-row.is-assistant').length >= 1")
        wait_for_function(page, "getComputedStyle(document.querySelector('.mode-switch')).display === 'none'")
        assert page.locator(".mode-switch").is_hidden()
        assert page.locator("#chatPanel").evaluate("(el) => el.classList.contains('is-chatting')")
        g1 = _geom(page)
        _assert_composer_bottom(g1, "after first message")
        assert g1["messages"]["display"] != "none" and g1["messages"]["overflowY"] == "auto"
        assert page.locator("#quickPrompts").is_hidden()
        assert page.locator("#quickPromptsHeading").is_hidden()
        assert page.locator(".more-prompts").is_hidden()
        print("PASS: first sent message hides mode tabs and recommendation cards; bottom controls stay pinned")

        # More messages: only the transcript gets taller/scrolls; page itself never scrolls.
        for i in range(2, 8):
            _send(page, f"第{i}条消息：再说说配菜和份量怎么安排")
            n = i
            wait_for_function(page, f"document.querySelectorAll('.message-row.is-assistant').length >= {n}")
        page.wait_for_timeout(100)
        g2 = _geom(page)
        _assert_composer_bottom(g2, "long transcript")
        assert g2["messages"]["overflowY"] == "auto"
        assert g2["messages"]["scrollHeight"] > g2["messages"]["clientHeight"], g2["messages"]
        assert g2["messages"]["scrollTop"] > 0, g2["messages"]
        assert g2["messages"]["scrollTop"] + g2["messages"]["clientHeight"] >= g2["messages"]["scrollHeight"] - 4
        assert page.locator("#messageInput").is_visible()
        assert page.locator("#quickPrompts").is_hidden()
        page.screenshot(path=str(SHOTS / "chat-layout-scrolled.png"))
        print("PASS: messages area scrolls independently, page scroll is 0, bottom controls remain placed")

        # This mocked /api/chat never reaches the server, so reload has no server history:
        # the page is a fresh initial state again (tabs visible, composer pinned).
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#chatPanel:not([hidden])")
        wait_for_function(page, "getComputedStyle(document.querySelector('.mode-switch')).display !== 'none'")
        assert page.locator("#messages").is_hidden()
        g3 = _geom(page)
        _assert_composer_bottom(g3, "after reload")
        print("PASS: fresh reload restores initial tabs and keeps pinned layout")

        # With a transcript, new chat clears it and restores the initial tabs.
        _send(page, "再发一条，然后点新对话")
        page.wait_for_selector(".message-row.is-user")
        wait_for_function(page, "getComputedStyle(document.querySelector('.mode-switch')).display === 'none'")
        page.click("#topbarNewChatBtn")
        wait_for_function(page, "getComputedStyle(document.querySelector('.mode-switch')).display !== 'none'")
        assert page.locator(".mode-switch").is_visible()
        g4 = _geom(page)
        _assert_composer_bottom(g4, "new chat initial")
        assert page.locator("#quickPrompts").is_visible()
        assert page.locator("#quickPromptsHeading").is_visible()
        assert page.locator(".more-prompts").is_visible()
        print("PASS: new chat restores mode tabs and recommendation cards for the initial state")

        # Mobile viewport: no horizontal overflow and same pinned composer / tab behavior.
        page.set_viewport_size({"width": 375, "height": 812})
        page.wait_for_timeout(200)
        gm = _geom(page)
        assert gm["docW"] <= gm["vw"], (gm["docW"], gm["vw"])
        _assert_composer_bottom(gm, "mobile initial")
        assert page.locator(".mode-switch").is_visible()
        _send(page, "手机上也先看看今天的建议")
        page.wait_for_selector(".message-row.is-user")
        wait_for_function(page, "getComputedStyle(document.querySelector('.mode-switch')).display === 'none'")
        gm2 = _geom(page)
        assert gm2["docW"] <= gm2["vw"], (gm2["docW"], gm2["vw"])
        _assert_composer_bottom(gm2, "mobile after message")
        assert page.locator("#quickPrompts").is_hidden()
        print("PASS: mobile layout has no horizontal overflow, same tab/composer/recommendation behavior")

        # Simulate a Windows window whose outer bottom sits 40px below the work area
        # (e.g. window/fullscreen extending under the taskbar): composer must lift 40px.
        page.add_init_script(
            "Object.defineProperty(window, 'screenY', {get: () => 0});"
            "Object.defineProperty(window, 'outerHeight', {get: () => 940});"
        )
        page.set_viewport_size({"width": 1280, "height": 900})
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#chatPanel:not([hidden])")
        wait_for_function(
            page,
            "getComputedStyle(document.documentElement).getPropertyValue('--viewport-safe-bottom').trim() === '40px'",
        )
        gt = _geom(page)
        assert gt["voiceStatus"]["bottom"] <= gt["vh"] - 50 + 1, (gt["voiceStatus"], gt["vh"])
        assert gt["voiceStatus"]["bottom"] >= gt["vh"] - 60, (gt["voiceStatus"], gt["vh"])
        assert gt["options"]["y"] >= gt["composer"]["bottom"] - 1, (gt["options"], gt["composer"])
        print("PASS: taskbar overlap lifts the bottom controls above the 40px covered strip")

        assert errors == [], errors
        browser.close()
    print("ALL CHAT LAYOUT CHECKS PASSED")


if __name__ == "__main__":
    main()
