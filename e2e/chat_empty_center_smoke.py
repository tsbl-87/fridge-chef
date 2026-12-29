"""新对话空态输入区居中；首次提问立即贴底；新对话与缩放后恢复对应布局。"""

from __future__ import annotations

import json
import time
import urllib.request

from _support import ARTIFACTS, BASE, wait_for_function
from playwright.sync_api import sync_playwright


def delete_account(token: str, password: str) -> int:
    request = urllib.request.Request(
        BASE + "/api/me",
        data=json.dumps({"password": password}).encode("utf-8"),
        method="DELETE",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.status


def geom(page):
    return page.evaluate(
        """() => {
          const panel = document.getElementById('chatPanel');
          const composer = document.querySelector('.composer');
          const bottom = document.querySelector('.chat-bottom');
          const prompts = document.querySelector('.more-prompts');
          const options = document.querySelector('.chat-options');
          const voiceStatus = document.getElementById('voiceStatus');
          const messages = document.getElementById('messages');
          const cr = composer.getBoundingClientRect();
          const br = bottom.getBoundingClientRect();
          const pr = prompts.getBoundingClientRect();
          const or = options.getBoundingClientRect();
          const vr = voiceStatus.getBoundingClientRect();
          const mr = messages.getBoundingClientRect();
          return {
            centered: panel.classList.contains('is-empty-centered'),
            chatting: panel.classList.contains('is-chatting'),
            center: cr.top + cr.height / 2,
            composerTop: cr.top,
            composerBottom: cr.bottom,
            blockTop: br.top,
            promptBottom: pr.bottom,
            optionsBottom: or.bottom,
            voiceBottom: vr.bottom,
            vh: window.innerHeight,
            vw: window.innerWidth,
            modeVisible: getComputedStyle(document.querySelector('.mode-switch')).display !== 'none',
            quickVisible: !document.getElementById('quickPrompts').hidden,
            messagesHidden: messages.hidden,
            messagesOverflow: getComputedStyle(messages).overflowY,
            messagesHeight: mr.height,
            panelScrollH: panel.scrollHeight,
            panelClientH: panel.clientHeight,
            panelScrollTop: panel.scrollTop,
            docH: document.documentElement.scrollHeight,
            docW: document.documentElement.scrollWidth,
          };
        }"""
    )


def assert_centered_empty(g, label: str) -> None:
    assert g["centered"] and not g["chatting"], (label, g)
    assert abs(g["center"] - g["vh"] / 2) <= 8, (label, g)
    assert g["blockTop"] >= g["promptBottom"] + 12, (label, g)
    assert g["optionsBottom"] <= g["vh"] + 1 and g["voiceBottom"] <= g["vh"] + 1, (label, g)
    assert g["panelScrollTop"] == 0 and g["panelScrollH"] <= g["panelClientH"] + 1, (label, g)
    assert g["docH"] <= g["vh"] + 1, (label, g)


def assert_pinned_bottom(g, label: str) -> None:
    assert not g["centered"] and g["chatting"], (label, g)
    assert g["composerBottom"] >= g["vh"] - 150, (label, g)
    assert g["optionsBottom"] <= g["vh"] + 1, (label, g)
    assert g["voiceBottom"] <= g["vh"] + 1, (label, g)
    assert g["voiceBottom"] >= g["vh"] - 20, (label, g)
    assert g["docH"] <= g["vh"] + 1, (label, g)


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 921, "height": 1471})
        page.set_default_timeout(30000)
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(BASE + "/ui", wait_until="domcontentloaded", timeout=40000)
        page.wait_for_timeout(600)
        stamp = str(int(time.time() * 1000))[-8:]
        username = "emptycenter" + stamp
        password = "EmptyCenter" + stamp + "!aA"
        reg = page.evaluate(
            """async ([username, password]) => {
                const r = await fetch('/api/auth/register', {
                    method: 'POST', headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({username, password})
                });
                const data = await r.json();
                return {status: r.status, token: data.access_token || ''};
            }""",
            [username, password],
        )
        assert reg["status"] in (200, 201), reg
        token = reg["token"]

        reply = "已收到，这条回复用于确认发送后输入区仍在底部。"
        counter = {"n": 0}

        def fast_chat(route):
            if route.request.method != "POST":
                route.continue_()
                return
            counter["n"] += 1
            content = "\n" + reply + f"（第 {counter['n']} 次）"
            body = "".join(
                "data: " + json.dumps(item, ensure_ascii=False) + "\n\n"
                for item in (
                    {"type": "delta", "content": content},
                    {"type": "final", "content": content, "message_id": None},
                )
            ) + "data: [DONE]\n\n"
            route.fulfill(status=200, content_type="text/event-stream", body=body)

        page.route("**/api/chat", fast_chat)
        try:
            page.goto(BASE + "/ui", wait_until="networkidle", timeout=40000)
            page.wait_for_selector("#chatPanel:not([hidden])", timeout=15000)
            page.wait_for_selector(".quick-prompts .prompt-chip:visible", timeout=15000)
            page.wait_for_timeout(250)

            initial = geom(page)
            assert_centered_empty(initial, "initial tall viewport")
            assert initial["modeVisible"] and initial["messagesHidden"], initial
            assert initial["quickVisible"], initial
            page.screenshot(path=str(ARTIFACTS / "chat-empty-centered.png"))
            print("PASS: tall empty chat centers the composer at the viewport middle")

            # 窗口变矮时放不下推荐问法 + 居中输入区，回到原有贴底布局，不出现遮挡。
            page.set_viewport_size({"width": 1280, "height": 900})
            wait_for_function(
                page,
                "!document.getElementById('chatPanel').classList.contains('is-empty-centered')",
            )
            page.wait_for_timeout(200)
            short = geom(page)
            assert not short["centered"] and not short["chatting"], short
            assert short["optionsBottom"] <= short["vh"] + 1, short
            assert short["voiceBottom"] >= short["vh"] - 20, short
            assert short["blockTop"] >= short["promptBottom"], short

            page.set_viewport_size({"width": 921, "height": 1471})
            wait_for_function(
                page,
                "document.getElementById('chatPanel').classList.contains('is-empty-centered')",
            )
            wait_for_function(
                page,
                "Math.abs((() => { const r = document.querySelector('.composer').getBoundingClientRect(); return r.top + r.height / 2; })() - innerHeight / 2) <= 2",
            )
            page.wait_for_timeout(150)
            print("PASS: insufficient height falls back to bottom, tall viewport centers again")

            # 在居中的新对话里发出第一条消息：同步阶段就切换为聊天态，输入区立刻贴底。
            page.fill("#messageInput", "第一条：今天吃什么")
            started = time.monotonic()
            page.press("#messageInput", "Enter")
            wait_for_function(
                page,
                "document.getElementById('chatPanel').classList.contains('is-chatting') && "
                "!document.getElementById('chatPanel').classList.contains('is-empty-centered')",
                timeout=2000,
            )
            elapsed = time.monotonic() - started
            after_ask = geom(page)
            assert_pinned_bottom(after_ask, "after first ask")
            assert after_ask["messagesOverflow"] == "auto" and not after_ask["messagesHidden"], after_ask
            page.screenshot(path=str(ARTIFACTS / "chat-empty-after-ask.png"))
            print(f"PASS: first question moves composer to bottom immediately ({elapsed * 1000:.0f} ms)")

            wait_for_function(page, "!document.getElementById('sendBtn').disabled", timeout=15000)
            page.click("#topbarNewChatBtn")
            wait_for_function(
                page,
                "document.getElementById('chatPanel').classList.contains('is-empty-centered')",
            )
            page.wait_for_selector(".quick-prompts .prompt-chip:visible", timeout=15000)
            page.wait_for_timeout(200)
            new_chat = geom(page)
            assert_centered_empty(new_chat, "new chat")
            assert new_chat["messagesHidden"] and new_chat["quickVisible"], new_chat
            print("PASS: new chat returns to the centered empty state")

            # 点击推荐问法也走同一提问入口，同样立刻贴底。
            page.locator(".quick-prompts .prompt-chip").first.click()
            wait_for_function(
                page,
                "document.getElementById('chatPanel').classList.contains('is-chatting') && "
                "!document.getElementById('chatPanel').classList.contains('is-empty-centered')",
                timeout=2000,
            )
            after_chip = geom(page)
            assert_pinned_bottom(after_chip, "after quick prompt")
            wait_for_function(page, "!document.getElementById('sendBtn').disabled", timeout=15000)
            print("PASS: clicking a suggested question also pins the composer immediately")

            # 模式切换会插入引导提示，顶部变高后必须重新校准，不能压住提示文字。
            page.click("#topbarNewChatBtn")
            wait_for_function(
                page,
                "document.getElementById('chatPanel').classList.contains('is-empty-centered')",
            )
            page.click(".mode-tab[data-direction='fitness']")
            wait_for_function(
                page,
                "document.querySelector('.empty-note')?.innerText.includes('健身模式已开启')",
            )
            wait_for_function(
                page,
                "!document.getElementById('chatPanel').classList.contains('is-empty-centered')",
            )
            page.wait_for_timeout(200)
            guide = geom(page)
            assert not guide["centered"] and not guide["chatting"], guide
            assert guide["blockTop"] >= guide["promptBottom"] + 12, guide
            assert guide["optionsBottom"] <= guide["vh"] + 1, guide
            assert guide["voiceBottom"] >= guide["vh"] - 20, guide
            print("PASS: mode guide recomputes layout and falls back without overlapping")

            assert not errors, errors
            print("ALL EMPTY CHAT CENTERING CHECKS PASSED")
        finally:
            print("delete_status", delete_account(token, password))
            browser.close()


if __name__ == "__main__":
    main()
