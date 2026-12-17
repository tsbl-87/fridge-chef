"""T-23 验收：助手回复 TTS 控件与接线的静态契约。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_tts_controls_present() -> None:
    html = client.get("/ui").text
    assert 'id="autoSpeakToggle"' in html
    assert "自动朗读" in html
    assert 'id="stopSpeakBtn"' in html
    assert "停止朗读" in html


def test_chat_tts_contract_in_script() -> None:
    js = client.get("/static/chat.js").text
    for token in (
        "SpeechSynthesisUtterance",
        "speechSynthesis.speak",
        "speakReply",
        "stopSpeaking",
        "fridgechef_auto_speak",
        "is-speaking",
        "utterance.lang = \"zh-CN\"",
    ):
        assert token in js
