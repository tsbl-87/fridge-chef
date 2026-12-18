"""自动朗读：已迁到设置页；聊天页保留停止朗读和实时读取配置。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_tts_controls_present() -> None:
    html = client.get("/ui").text
    assert 'id="autoSpeakToggle"' not in html
    assert "自动朗读" not in html
    assert 'id="stopSpeakBtn"' in html
    assert "停止朗读" in html
    settings = client.get("/ui/settings").text
    assert 'id="autoSpeakToggle"' in settings
    assert "自动朗读" in settings


def test_chat_tts_contract_in_script() -> None:
    js = client.get("/static/chat.js").text
    for token in (
        "SpeechSynthesisUtterance",
        "speechSynthesis.speak",
        "speakReply",
        "stopSpeaking",
        "fridgechef_auto_speak",
        "is-speaking",
        'utterance.lang = "zh-CN"',
        'addEventListener("storage"',
        "syncAutoSpeakSetting",
        'addEventListener("pageshow"',
    ):
        assert token in js


def test_recipe_page_also_reads_auto_speak_live() -> None:
    js = client.get("/static/recipe.js").text
    assert "fridgechef_auto_speak" in js
    assert 'addEventListener("storage"' in js
    assert "syncTtsSettingsFromStorage" in js
