"""设置页：三种语言、语音播报开关/音量、普通默认模式、入口链接。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_settings_page_controls_and_defaults() -> None:
    page = client.get("/ui/settings")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    for token in (
        "简体中文",
        "English",
        "Español",
        'name="language"',
        'value="zh-CN"',
        'value="en"',
        'value="es"',
        'id="ttsEnabled"',
        'id="ttsVolume"',
        'min="0" max="100" step="5" value="100"',
        'id="currentMode"',
        "普通（默认）",
        "/static/i18n.js",
        "/static/settings.js",
    ):
        assert token in page.text
    assert client.get("/static/settings.js").status_code == 200
    assert client.get("/static/settings.css").status_code == 200
    assert client.get("/static/i18n.js").status_code == 200


def test_settings_links_exist_and_default_mode_is_normal() -> None:
    for url in ("/ui", "/ui/profile", "/ui/recipe/1"):
        assert 'href="/ui/settings"' in client.get(url).text
    profile = client.get("/ui/profile").text
    assert "健康饮食" not in profile
    assert "普通" in profile


def test_i18n_has_three_languages() -> None:
    js = client.get("/static/i18n.js").text
    for token in ("zh-CN", "en", "es", "fridgechef_language", "Settings", "Ajustes"):
        assert token in js


def test_settings_script_persists_preferences() -> None:
    js = client.get("/static/settings.js").text
    for token in (
        "fridgechef_language",
        "fridgechef_auto_speak",
        "fridgechef_tts_volume",
        "FridgeChefI18n",
        "loadCurrentMode",
        "普通（默认）",
    ):
        assert token in js
