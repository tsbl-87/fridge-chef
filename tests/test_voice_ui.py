"""T-21 验收：语音输入按钮 / 本机录音 → 离线转写 / 失败兜底（静态契约）。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_voice_button_and_accessible_name() -> None:
    html = client.get("/ui").text
    assert 'id="voiceBtn"' in html
    assert "按住说话" in html
    assert 'aria-label="按住说话，松开结束"' in html
    assert 'id="voiceStatus"' in html


def test_local_recording_and_error_fallback_present() -> None:
    js = client.get("/static/chat.js").text
    assert "SpeechRecognition" not in js
    assert "getUserMedia" in js
    assert "MediaRecorder" in js
    assert "/api/voice/transcribe" in js
    assert "encodeBlobToWav" in js
    assert "audioBufferToWav" in js
    assert "麦克风不可用，请用文字输入" in js
    assert "recorder.onstop" in js
    assert "messageInput.value = voiceTranscript" in js
    assert "voiceBtn.addEventListener(\"pointerdown\"" in js
    assert "window.addEventListener(\"pointerup\"" in js


def test_browser_speech_fallback_is_loaded_and_used_when_server_engine_missing() -> None:
    chat_html = client.get("/ui").text
    recipe_html = client.get("/ui/recipe/1").text
    browser_js = client.get("/static/browser-speech.js").text
    chat_js = client.get("/static/chat.js").text
    recipe_js = client.get("/static/recipe.js").text
    assert "/static/browser-speech.js" in chat_html
    assert "/static/browser-speech.js" in recipe_html
    assert "SpeechRecognition" in browser_js
    assert "webkitSpeechRecognition" in browser_js
    assert "FridgeChefBrowserSpeech" in browser_js
    assert "/api/voice/status" in chat_js
    assert "/api/voice/status" in recipe_js
    assert "FridgeChefBrowserSpeech" in chat_js
    assert "FridgeChefBrowserSpeech" in recipe_js
    assert "/api/voice/ask" in chat_js
    assert "/api/voice/ask-audio" in chat_js
    assert "voiceServerEngine" in chat_js
    assert "/static/audio-input.js" in chat_html
    assert "/static/audio-input.js" in recipe_html
    assert "FridgeChefAudioInput.openMicrophone" in chat_js
    assert "FridgeChefAudioInput.openMicrophone" in recipe_js
