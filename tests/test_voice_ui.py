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
