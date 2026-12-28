"""T-120 前端契约：Cookie 会话适配脚本接入所有页面，页面脚本不再把 token 存 localStorage。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"

PAGES = {
    "chat.html": ["chat.js"],
    "recipe.html": ["recipe.js"],
    "health.html": ["progress.js", "report.js", "shopping.js"],
    "fitness.html": ["fitness.js", "profile.js"],
    "recipes.html": ["create-recipe.js", "my-recipes.js", "favorites.js"],
    "settings.html": ["settings.js"],
}


def _read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def test_auth_session_script_contract() -> None:
    text = _read("auth-session.js")
    for needle in (
        "fridgechef_csrf",
        "X-CSRF-Token",
        "fridgechef_refresh_token",  # 仅用于清理旧版 localStorage 遗留
        "fridgechef_token",
        "/api/auth/refresh",
        "window.fetch",
        "status !== 401",
        "refreshPromise",
        'credentials = "same-origin"',
        "clearLegacy",
    ):
        assert needle in text, needle


def test_all_pages_load_auth_session_before_page_script() -> None:
    for html, scripts in PAGES.items():
        text = _read(html)
        assert "/static/auth-session.js" in text, html
        for script in scripts:
            assert "/static/" + script in text, (html, script)
            assert text.index("/static/auth-session.js") < text.index("/static/" + script), html


def test_page_scripts_no_longer_store_tokens_in_localstorage() -> None:
    for scripts in PAGES.values():
        for script in scripts:
            text = _read(script)
            assert "fridgechef_token" not in text, script
            assert "fridgechef_refresh_token" not in text, script
            assert "localStorage.setItem(TOKEN_KEY" not in text, script
            assert 'Authorization: "Bearer "' not in text, script


def test_chat_uses_cookie_session_and_logout_without_exposing_tokens() -> None:
    text = _read("chat.js")
    assert "window.fridgechefAuth.clear()" in text
    assert 'fetch("/api/auth/logout", { method: "POST" })' in text
    assert "data.access_token" not in text
    assert "data.refresh_token" not in text


def test_settings_delete_account_clears_legacy_tokens() -> None:
    text = _read("settings.js")
    assert "window.fridgechefAuth.clear()" in text
    assert "localStorage.removeItem(TOKEN_KEY)" not in text


def test_login_and_register_responses_carry_refresh_token() -> None:
    from app.schemas import TokenResponse

    fields = TokenResponse.model_fields
    assert "refresh_token" in fields
    assert fields["refresh_token"].default is None
