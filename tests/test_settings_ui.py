"""设置页：多语言搜索选择器、语音播报开关/音量、普通默认模式、入口链接。"""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_settings_page_controls_and_defaults() -> None:
    page = client.get("/ui/settings")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    for token in (
        "简体中文",
        'id="languageButton"',
        'role="combobox"',
        'aria-haspopup="listbox"',
        'id="languageSearch"',
        'id="languageList"',
        'id="languageCurrent"',
        "搜索语言",
        'id="autoSpeakToggle"',
        'id="ttsVolume"',
        'min="0" max="100" step="5" value="100"',
        'id="exportDataBtn"',
        'id="deleteAccountBtn"',
        'id="privacyStatus"',
        'id="memoryEnabledToggle"',
        'id="memoryList"',
        'id="memoryStatus"',
        'id="sensitiveConsentToggle"',
        'id="saveSensitiveConsent"',
        "长期记忆",
        "自动记忆（长期记忆）",
        "敏感信息处理单独同意",
        "/static/locales.js",
        "/static/i18n.js",
        "/static/settings.js",
    ):
        assert token in page.text
    assert 'id="memoryForm"' not in page.text
    assert 'id="memoryInput"' not in page.text
    for removed in ('id="currentMode"', 'id="modeDetail"', "当前模式", "运行模式", "去聊天里切换模式"):
        assert removed not in page.text
    assert client.get("/static/settings.js").status_code == 200
    assert client.get("/static/settings.css").status_code == 200
    assert client.get("/static/i18n.js").status_code == 200
    settings_js = client.get("/static/settings.js").text
    # 目前只提供简体中文：语言下拉里不再出现其它语种。
    assert "简体中文" in settings_js
    for removed in ("English", "Español", "日本語", "한국어", "Français", "Deutsch", "العربية", "हिन्दी"):
        assert removed not in settings_js


def test_settings_links_exist_and_default_mode_is_normal() -> None:
    assert 'href="/ui/settings"' in client.get("/ui").text
    nav = client.get("/static/app-nav.js").text
    assert '["/ui/settings", "设置"]' in nav
    for url in ("/ui/profile", "/ui/recipe/1", "/ui/health", "/ui/fitness", "/ui/recipes"):
        assert "/static/app-nav.js" in client.get(url).text, url
    profile = client.get("/ui/profile").text
    assert "健康饮食管家" not in profile
    assert "爱吃" in profile


def test_settings_delete_account_uses_inline_confirmation() -> None:
    page = client.get("/ui/settings").text
    for token in (
        'id="deleteAccountConfirm"',
        'id="deleteAccountPassword"',
        'id="confirmDeleteAccountBtn"',
        'id="cancelDeleteAccountBtn"',
    ):
        assert token in page, token
    script = client.get("/static/settings.js").text
    assert "window.prompt" not in script
    assert "window.confirm" not in script
    assert "deleteAccountConfirm" in script


def test_i18n_has_three_languages() -> None:
    js = client.get("/static/i18n.js").text
    for token in (
        "zh-CN", "zh-TW", "en", "es", "ja", "ko", "fr", "de", "ru", "ar",
        "fridgechef_language", "Settings", "Ajustes",
    ):
        assert token in js


def test_settings_script_persists_preferences() -> None:
    js = client.get("/static/settings.js").text
    for token in (
        "fridgechef_language",
        "fridgechef_auto_speak",
        "fridgechef_tts_volume",
        "autoSpeakToggle",
        "FridgeChefI18n",
        "LANGUAGE_OPTIONS",
        "renderLanguageOptions",
        "languageSearch",
        "exportMyData",
        "deleteMyAccount",
    ):
        assert token in js
    assert "loadCurrentMode" not in js
    assert "modeFromProfile" not in js


def test_settings_center_has_general_profile_and_appearance_categories() -> None:
    page = client.get("/ui/settings").text
    for token in (
        'role="tablist"',
        'id="settingsTab-general"',
        'id="settingsTab-profile"',
        'id="settingsTab-appearance"',
        'id="settingsTab-privacy"',
        "通用",
        "个人主页",
        "外观",
        "隐私与数据",
        'id="settingsPanel-general"',
        'id="settingsPanel-profile"',
        'id="settingsPanel-appearance"',
        'id="settingsPanel-privacy"',
        'id="settingsUsername"',
        'id="settingsUsernameInput"',
        'id="profileNameForm"',
        'id="saveUsernameBtn"',
        'id="settingsProfileSummary"',
        'id="fontScaleStandard"',
        'id="fontScaleLarge"',
        'id="reduceMotionToggle"',
        'id="appearanceStatus"',
        "/static/app-nav.css",
        "/static/app-nav.js",
        "/static/appearance.css",
        "/static/appearance.js",
    ):
        assert token in page
    assert "套餐与积分" not in page
    assert "快捷键" not in page

    js = client.get("/static/settings.js").text
    for token in (
        "activateSettingsCategory",
        "FridgeChefAppearance",
        "syncAppearanceControls",
        "saveProfileName",
        "/api/auth/me",
        "settingsFontScale",
        "reduceMotionToggle",
    ):
        assert token in js
    appearance_js = client.get("/static/appearance.js").text
    for token in (
        "fridgechef_font_scale",
        "fridgechef_reduce_motion",
        "root.dataset.fontScale",
        "root.dataset.reduceMotion",
    ):
        assert token in appearance_js
    appearance_css = client.get("/static/appearance.css").text
    for token in ('html[data-font-scale="large"]', 'html[data-reduce-motion="1"]'):
        assert token in appearance_css


def test_appearance_preferences_are_loaded_on_every_page() -> None:
    for url in (
        "/ui", "/ui/settings", "/ui/profile", "/ui/progress", "/ui/recipe/1",
        "/ui/favorites", "/ui/my-recipes", "/ui/recipes/new", "/ui/report",
        "/ui/shopping", "/ui/health-rules", "/ui/health?tab=tools",
    ):
        html = client.get(url).text
        assert "/static/appearance.js" in html, url
        assert "/static/appearance.css" in html, url


def test_locale_catalog_has_complete_major_languages() -> None:
    locales = Path(__file__).resolve().parents[1] / "app" / "static" / "locales"
    files = sorted(locales.glob("*.json"))
    assert len(files) == 20
    baseline = None
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        # 2026-12-29：品牌只留「好好吃饭」，移除 3 个旧品牌键后与 i18n.js EN 字典一致的 503 键。
        assert len(data) == 503
        assert all(isinstance(value, str) and value.strip() for value in data.values())
        for privacy_key in ("我的数据", "导出我的数据", "删除账号"):
            assert privacy_key in data
        for ui_key in (
            "健康总览",
            "餐单提醒",
            "糖尿病餐单：每餐估算 GL 控制在 40 以内（份量护栏）；单餐 GL ≥ 20 会显示教育性提醒（常见高 GL 分级，不是临床上限）。「达标」仅指热量与宏量目标。",
        ):
            assert ui_key in data
        if baseline is None:
            baseline = set(data)
        else:
            assert set(data) == baseline
    # 2026-12-29：目前只提供简体中文。语言包仍按语种拆分保留，但引导脚本只放行 active 里的语种。
    loader = client.get("/static/locales.js")
    assert loader.status_code == 200
    assert len(loader.content) < 5000
    assert 'var active = ["zh-CN"]' in loader.text
    assert "/static/locales/" in loader.text
    for path in files:
        code = path.stem
        assert json.dumps(code) in loader.text
        chunk = client.get(f"/static/locales/{code}.js")
        assert chunk.status_code == 200
        assert f'window.FridgeChefLocales[{json.dumps(code)}] = ' in chunk.text
    # i18n.js 保留按需加载/切换语言的逻辑与内联 EN/ES/zh-CN 字典。
    i18n_js = client.get("/static/i18n.js").text
    for token in ("ensureLocale", "localeScriptLoading", "/static/locales/", "function setLanguage"):
        assert token in i18n_js



def test_all_locales_preserve_placeholders() -> None:
    import re

    locales = Path(__file__).resolve().parents[1] / "app" / "static" / "locales"
    placeholder = re.compile(r"\{[A-Za-z_]\w*\}")
    for path in sorted(locales.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert len(data) == 503
        for key, value in data.items():
            # 键是中文源文案、值是译文；位占符必须原样保留（不因翻译丢参数或重命名变量）。
            assert placeholder.findall(value) == placeholder.findall(key), (path.stem, key)
            assert value.strip()
