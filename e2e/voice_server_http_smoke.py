"""服务器离线语音识别（sherpa 引擎）下的聊天语音：WAV 走 HTTP，不依赖浏览器厂商识别。"""

from __future__ import annotations

import json
import time
import urllib.request

from _support import BASE, wait_for_function
from kitchen_voice_smoke import RECORDER_STUB, SPEECH_STUB
from playwright.sync_api import sync_playwright

REPLY = "今天已经摄入热量 0 kcal；请先到「健身档案」页补全身高、体重和活动量。"
STATUS = {
    "server_available": True,
    "engine": "sherpa-onnx-paraformer-offline",
    "browser_fallback": True,
}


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
    username = "voiceserver" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    state: dict = {"transcribe": [], "ask_audio": []}

    def handle_status(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(STATUS))

    def handle_transcribe(route):
        request = route.request
        state["transcribe"].append(
            {
                "content_type": request.headers.get("content-type", ""),
                "bytes": request.post_data_buffer or b"",
            }
        )
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {"text": "明天早餐吃什么", "language": "zh-CN", "engine": STATUS["engine"]},
                ensure_ascii=False,
            ),
        )

    def handle_ask_audio(route):
        request = route.request
        state["ask_audio"].append(
            {
                "content_type": request.headers.get("content-type", ""),
                "bytes": request.post_data_buffer or b"",
            }
        )
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "transcript": "今天还能吃多少",
                    "engine": STATUS["engine"],
                    "matched": True,
                    "answer": REPLY,
                    "speak_text": REPLY,
                    "sources": [],
                    "mode": "voice-command",
                },
                ensure_ascii=False,
            ),
        )

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        context.add_init_script(SPEECH_STUB)
        context.add_init_script(RECORDER_STUB)
        context.add_cookies([{"name": "fridgechef_access", "value": token, "url": BASE}])
        context.add_init_script(f"localStorage.setItem('fridgechef_token', {token!r});")
        page = context.new_page()
        errors: list[str] = []
        sockets: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("websocket", lambda ws: sockets.append(ws.url))
        page.route("**/api/voice/status", handle_status)
        page.route("**/api/voice/transcribe", handle_transcribe)
        page.route("**/api/voice/ask-audio", handle_ask_audio)
        page.goto(BASE + "/ui", wait_until="networkidle")
        page.wait_for_selector("#chatPanel:not([hidden])", timeout=10000)

        page.dispatch_event("#voiceBtn", "pointerdown", {"pointerType": "mouse", "button": 0})
        wait_for_function(
            page,
            "document.getElementById('voiceBtn').getAttribute('aria-pressed') === 'true'",
            timeout=10000,
        )
        page.wait_for_timeout(80)
        page.dispatch_event("body", "pointerup", {"pointerType": "mouse", "button": 0})
        wait_for_function(
            page,
            "document.getElementById('messageInput').value === '明天早餐吃什么'",
            timeout=10000,
        )
        assert "已转成文字" in page.locator("#voiceStatus").inner_text()
        assert state["transcribe"], "按住说话应上传 WAV 到 /api/voice/transcribe"
        transcribe = state["transcribe"][0]
        assert transcribe["content_type"].startswith("audio/wav"), transcribe["content_type"]
        assert transcribe["bytes"].startswith(b"RIFF"), transcribe["bytes"][:16]

        page.dispatch_event("#voiceWsBtn", "pointerdown", {"pointerType": "mouse", "button": 0})
        wait_for_function(
            page,
            "document.getElementById('voiceWsBtn').getAttribute('aria-pressed') === 'true'",
            timeout=10000,
        )
        page.wait_for_timeout(80)
        page.dispatch_event("body", "pointerup", {"pointerType": "mouse", "button": 0})
        wait_for_function(
            page,
            "document.getElementById('voiceStatus').textContent.includes('已回答')",
            timeout=10000,
        )
        assert state["ask_audio"], "语音快问应上传 WAV 到 /api/voice/ask-audio"
        ask_audio = state["ask_audio"][0]
        assert ask_audio["content_type"].startswith("audio/wav"), ask_audio["content_type"]
        assert ask_audio["bytes"].startswith(b"RIFF"), ask_audio["bytes"][:16]
        assert "今天已经摄入" in page.locator(".message-row.is-assistant p").last.inner_text()
        assert sockets == [], f"服务器引擎模式不应依赖 /ws/voice：{sockets}"
        assert not errors, errors
        print("PASS: server ASR mode uses HTTP WAV for push-to-talk and quick-ask")
        browser.close()


if __name__ == "__main__":
    main()
