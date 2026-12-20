# -*- coding: utf-8 -*-
"""T-188：浏览器端语音快问 — Cookie 鉴权连 /ws/voice，音频 WAV 直问并朗读回答。"""

from __future__ import annotations

import base64
import json
import re
import time
import urllib.request
from pathlib import Path

from _support import BASE, wait_for_function
from kitchen_voice_smoke import RECORDER_STUB, SPEECH_STUB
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
    username = "voicews" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    state: dict = {"connected": False, "audio": None}

    def handle_ws(ws):
        state["connected"] = True

        def on_message(message):
            try:
                data = json.loads(message)
            except (TypeError, ValueError):
                return
            state["audio"] = data
            ws.send(json.dumps({"type": "transcript", "text": "番茄炒蛋怎么做"}, ensure_ascii=False))
            ws.send(json.dumps({
                "type": "reply", "matched": True, "answer": "《番茄炒蛋》\n做法：1. 番茄切块\n2. 先炒鸡蛋",
                "sources": [{"title": "番茄炒蛋", "url": "/ui/recipe/1"}], "mode": "tfidf-bigram",
            }, ensure_ascii=False))

        ws.on_message(on_message)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        context.add_init_script(SPEECH_STUB)
        context.add_init_script(RECORDER_STUB)
        context.add_cookies([{"name": "fridgechef_access", "value": token, "url": BASE}])
        context.add_init_script(f"localStorage.setItem('fridgechef_token', {token!r});")
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda msg: print("BROWSER", msg.type, msg.text[:300]) if msg.type == "error" else None)
        page.route_web_socket(re.compile(r".*/ws/voice.*"), handle_ws)
        page.goto(BASE + "/ui", wait_until="networkidle")
        try:
            page.wait_for_selector("#chatPanel:not([hidden])", timeout=10000)
        except Exception:
            print("DEBUG_URL", page.url)
            print("DEBUG_BODY", page.locator("body").inner_text()[:1500])
            print("DEBUG_STATE", page.evaluate(
                "({chatHidden: document.getElementById('chatPanel')?.hidden, "
                "authHidden: document.getElementById('authPanel')?.hidden, "
                "offlineHidden: document.getElementById('offlineGate')?.hidden})"
            ))
            page.screenshot(path=str(Path("e2e-artifacts/debug-voice-ws.png")))
            raise
        page.wait_for_selector("#voiceWsBtn:not([disabled])")
        assert page.locator("#voiceWsBtn").inner_text() == "语音快问"
        assert page.locator("#voiceWsBtn").get_attribute("aria-pressed") == "false"

        page.locator("#voiceWsBtn").dispatch_event("pointerdown", {
            "pointerType": "mouse", "button": 0, "pointerId": 1,
        })
        wait_for_function(page, "document.getElementById('voiceWsBtn').getAttribute('aria-pressed') === 'true'")
        assert "正在听" in page.locator("#voiceWsBtn").inner_text()
        page.wait_for_timeout(80)
        page.dispatch_event("body", "pointerup", {"pointerType": "mouse", "button": 0, "pointerId": 1})

        wait_for_function(page, "document.getElementById('voiceWsBtn').getAttribute('aria-pressed') === 'false'")
        try:
            wait_for_function(page, "document.getElementById('messages').innerText.includes('《番茄炒蛋》')", timeout=10000)
        except Exception:
            print("DEBUG_WS", state)
            print("DEBUG_MSG", page.locator("#messages").inner_text()[:800])
            print("DEBUG_STATUS", page.locator("#voiceStatus").inner_text())
            print("DEBUG_BTN", page.locator("#voiceWsBtn").inner_text(), page.locator("#voiceWsBtn").get_attribute("aria-pressed"))
            page.screenshot(path=str(Path("e2e-artifacts/debug-voice-ws.png")))
            raise
        assert state["connected"], "应该通过浏览器 WebSocket 连 /ws/voice"
        audio = state["audio"] or {}
        assert audio.get("type") == "audio" and audio.get("mime_type") == "audio/wav"
        assert base64.b64decode(audio.get("audio_base64", "")).startswith(b"RIFF")
        messages = page.locator("#messages").inner_text()
        assert "番茄炒蛋怎么做" in messages and "先炒鸡蛋" in messages
        assert "已回答" in page.locator("#voiceStatus").inner_text()
        assert "语音快问" == page.locator("#voiceWsBtn").inner_text()
        wait_for_function(page, "window.__spoken.some((text) => text.includes('先炒鸡蛋'))")
        assert page.evaluate("window.__voice.stopped") >= 1
        assert not errors, errors
        print("PASS: browser cookie WS voice quick-answer sends WAV and renders/spells reply")
        browser.close()


if __name__ == "__main__":
    main()
