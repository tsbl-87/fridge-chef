"""T-181 厨房模式：点一下语音提问 → 转写填入 → 问当前步骤 → 回答自动念出。"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request

from _support import BASE, wait_for_function
from playwright.sync_api import sync_playwright

SPEECH_STUB = """
(() => {
  if (!window.speechSynthesis) return;
  window.__spoken = [];
  window.speechSynthesis.cancel = () => {};
  window.speechSynthesis.pause = () => {};
  window.speechSynthesis.resume = () => {};
  window.speechSynthesis.getVoices = () => [];
  window.speechSynthesis.speak = (utterance) => {
    window.__spoken.push(utterance.text);
    setTimeout(() => { try { if (utterance.onstart) utterance.onstart(); } catch (_e) {} }, 10);
    setTimeout(() => { try { if (utterance.onend) utterance.onend(); } catch (_e) {} }, 35);
  };
})();
"""

RECORDER_STUB = """
(() => {
  window.__voice = { stopped: 0 };
  const stream = { getTracks: () => [{ stop() { window.__voice.stopped += 1; } }] };
  try {
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia: async () => stream },
    });
  } catch (_e) {}
  class FakeAudioContext {
    constructor() { this.sampleRate = 48000; }
    async decodeAudioData() {
      return { sampleRate: 16000, getChannelData: () => new Float32Array([0.1, -0.2, 0.3, 0, 0.1]) };
    }
    async close() {}
  }
  window.AudioContext = FakeAudioContext;
  window.webkitAudioContext = FakeAudioContext;
  window.MediaRecorder = class {
    constructor(mediaStream) {
      this.stream = mediaStream;
      this.state = "inactive";
      this.ondataavailable = null;
      this.onstop = null;
    }
    start() {
      this.state = "recording";
      setTimeout(() => {
        if (this.ondataavailable) this.ondataavailable({ data: new Blob(["fake"], { type: "audio/webm" }) });
      }, 10);
    }
    stop() {
      this.state = "inactive";
      if (this.onstop) this.onstop();
    }
  };
})();
"""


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
    username = "kitchen" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    recipes = api("GET", "/api/recipes?query=" + urllib.parse.quote("蒜蓉菠菜"), token=token)
    recipe = next(r for r in recipes if r["title"] == "蒜蓉菠菜")
    recipe_id = recipe["id"]
    state = {"transcribe": None}

    def handle_transcribe(route):
        request = route.request
        state["transcribe"] = {
            "content_type": request.headers.get("content-type", ""),
            "bytes": request.post_data_buffer or b"",
        }
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"text": "还要多久？"}, ensure_ascii=False))

    def handle_cooking_ask(route):
        try:
            state.setdefault("cooking_ask", []).append(json.loads(route.request.post_data or "{}"))
        except ValueError:
            pass
        route.continue_()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        context.add_init_script(SPEECH_STUB)
        context.add_init_script(RECORDER_STUB)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route("**/api/voice/transcribe", handle_transcribe)
        page.route("**/cooking-ask", handle_cooking_ask)
        page.add_init_script(f"localStorage.setItem('fridgechef_token', {token!r});")

        page.goto(BASE + f"/ui/recipe/{recipe_id}", wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        page.wait_for_selector("#cookingQuick .cooking-question-chip")
        wait_for_function(page, "document.getElementById('ttsStatus').textContent === '做完了'", timeout=5000)
        assert page.locator("#cookingStep").input_value() == str(len(recipe["steps"])), "TTS 自动推进后应同步当前步骤"
        page.evaluate("window.__spoken = []")

        ingredient_boxes = page.locator("#ingredientList .ingredient-checkbox")
        assert ingredient_boxes.count() == len(recipe["ingredients"])
        ingredient_boxes.first.check()
        assert ingredient_boxes.first.is_checked()
        assert page.get_by_text(recipe["ingredients"][0]["name"], exact=True).count() >= 1

        assert page.locator("#cookingVoiceBtn").is_visible()
        assert page.locator("#cookingVoiceBtn").inner_text() == "点一下，说问题"
        page.click("#cookingVoiceBtn")
        wait_for_function(page, "document.getElementById('cookingVoiceBtn').getAttribute('aria-pressed') === 'true'")
        assert "正在听" in page.locator("#cookingVoiceBtn").inner_text()
        page.click("#cookingVoiceBtn")

        page.wait_for_selector("#cookingAnswer:not([hidden])")
        assert "第3步" in page.locator("#cookingAnswer").inner_text()
        assert page.locator("#cookingQuestion").input_value() == "还要多久？"
        assert state.get("cooking_ask") and state["cooking_ask"][-1].get("step_index") == len(recipe["steps"])
        wait_for_function(page, "window.__spoken.some((text) => text.startsWith('回答：'))", timeout=5000)
        assert page.locator("#cookingVoiceStatus").inner_text().startswith("回答已念出")
        assert page.locator("#cookingVoiceBtn").get_attribute("aria-pressed") == "false"
        assert page.locator("#cookingVoiceBtn").inner_text() == "点一下，说问题"
        assert state["transcribe"] and state["transcribe"]["bytes"].startswith(b"RIFF"), state["transcribe"]
        assert state["transcribe"]["content_type"].startswith("audio/wav")
        assert page.evaluate("window.__voice.stopped") >= 1
        assert not errors, errors
        print("PASS: tap-to-talk -> WAV transcribe -> cooking-ask -> answer spoken aloud")
        browser.close()


if __name__ == "__main__":
    main()
