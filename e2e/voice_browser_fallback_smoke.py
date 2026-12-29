"""Browser SpeechRecognition fallback when the server has no Windows offline ASR.

真实麦克风无法在 CI 中稳定注入，这里用浏览器端假 SpeechRecognition 驱动真实前端
分支与真实后端请求，验证“转写 → 输入/短问答 → 菜谱语音提问”的整条链路。
"""

from __future__ import annotations

import json
import time

from _support import BASE, wait_for_function
from playwright.sync_api import sync_playwright

FAKE_RECOGNITION = r"""
(() => {
  class FakeSpeechRecognition {
    constructor() {
      this.lang = "";
      this.continuous = false;
      this.interimResults = false;
      this.maxAlternatives = 1;
      this._ended = false;
      this._aborted = false;
    }
    start() {
      setTimeout(() => {
        if (this._ended || this._aborted) return;
        if (this.onstart) this.onstart();
        const text = String(window.__nextVoiceText || "今天还能吃多少");
        const row = [{ transcript: text }];
        row.isFinal = true;
        if (this.onresult) this.onresult({ results: [row] });
        this._ended = true;
        if (this.onend) this.onend();
      }, 100);
    }
    stop() {
      if (this._ended || this._aborted) return;
      this._ended = true;
      if (this.onend) this.onend();
    }
    abort() {
      this._aborted = true;
      this._ended = true;
    }
  }
  window.SpeechRecognition = FakeSpeechRecognition;
  window.webkitSpeechRecognition = FakeSpeechRecognition;
})();
"""


def _status_unavailable(route) -> None:
    route.fulfill(
        status=200,
        content_type="application/json",
        body=json.dumps({
            "server_available": False,
            "engine": None,
            "browser_fallback": True,
            "browser_fallback_online": True,
        }),
    )


def main() -> None:
    username = "voiceui" + str(int(time.time() * 1000))[-8:]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.add_init_script(FAKE_RECOGNITION)
        page.route("**/api/voice/status", _status_unavailable)
        page.goto(BASE + "/ui", wait_until="networkidle")
        page.wait_for_selector("#authPanel:not([hidden])")
        page.click("#registerTab")
        page.fill("#username", username)
        page.fill("#password", "secret123")
        page.click("#authSubmit")
        page.wait_for_selector("#chatPanel:not([hidden])")

        # 按住说话：浏览器识别结果填回输入框，不自动发送。
        page.evaluate("window.__nextVoiceText = '明天早餐吃什么'")
        page.dispatch_event("#voiceBtn", "pointerdown", {"pointerType": "mouse", "button": 0})
        wait_for_function(
            page,
            "document.getElementById('messageInput').value === '明天早餐吃什么' && "
            "document.getElementById('voiceStatus').textContent.includes('浏览器语音识别')",
            timeout=5000,
        )
        page.evaluate("window.dispatchEvent(new PointerEvent('pointerup'))")
        print("PASS: browser speech fills the chat input:", page.input_value("#messageInput"))

        # 语音快问：浏览器识别出的文本走 HTTP /api/voice/ask，不依赖云代理的 WS Cookie。
        page.evaluate("window.__nextVoiceText = '今天还能吃多少'")
        page.dispatch_event("#voiceWsBtn", "pointerdown", {"pointerType": "mouse", "button": 0})
        wait_for_function(
            page,
            "document.getElementById('voiceStatus').textContent.includes('已回答')",
            timeout=10000,
        )
        page.evaluate("window.dispatchEvent(new PointerEvent('pointerup'))")
        user_line = page.locator(".message-row.is-user p").last.inner_text()
        assert user_line == "今天还能吃多少", user_line
        answer = page.locator(".message-row.is-assistant p").last.inner_text()
        assert "已经摄入" in answer or "今天已摄入" in answer, answer
        print("PASS: browser speech quick-ask answer:", answer[:70])

        # 菜谱页：浏览器识别结果进入同一烹饪问答与 TTS 流程。
        page.evaluate("window.__nextVoiceText = '西兰花要煮多久'")
        page.goto(BASE + "/ui/recipe/1", wait_until="networkidle")
        page.wait_for_selector("#cookingVoiceBtn")
        page.click("#cookingVoiceBtn")
        wait_for_function(
            page,
            "document.getElementById('cookingVoiceStatus').textContent.includes('回答') || "
            "document.getElementById('cookingVoiceStatus').textContent.includes('语音播报')",
            timeout=10000,
        )
        status = page.locator("#cookingVoiceStatus").inner_text()
        assert "失败" not in status and "不能" not in status, status
        print("PASS: browser speech recipe question:", status[:90])

        assert errors == [], errors
        browser.close()
    print("BROWSER SPEECH FALLBACK UI SMOKE PASSED")


if __name__ == "__main__":
    main()
