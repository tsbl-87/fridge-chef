"""P1-2 前端契约：auth-session.js 接入 8 个页面，登录保存 refresh、登出清理。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"

PAGES = {
    "chat.html": "chat.js",
    "recipe.html": "recipe.js",
    "profile.html": "profile.js",
    "progress.html": "progress.js",
    "favorites.html": "favorites.js",
    "settings.html": "settings.js",
    "create-recipe.html": "create-recipe.js",
    "my-recipes.html": "my-recipes.js",
}


def _read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def test_auth_session_script_contract() -> None:
    text = _read("auth-session.js")
    for needle in (
        "fridgechef_refresh_token",
        "/api/auth/refresh",
        "window.fetch",
        "status !== 401",
        "refreshPromise",
        "Authorization",
        "clearTokens",
    ):
        assert needle in text, needle


def test_all_pages_load_auth_session_before_page_script() -> None:
    for html, script in PAGES.items():
        text = _read(html)
        assert "/static/auth-session.js" in text, html
        assert text.index("/static/auth-session.js") < text.index("/static/" + script), html


def test_chat_stores_refresh_and_logout_sends_it() -> None:
    text = _read("chat.js")
    assert 'localStorage.setItem("fridgechef_refresh_token", data.refresh_token)' in text
    assert 'localStorage.removeItem("fridgechef_refresh_token")' in text
    assert "previousRefresh" in text
    assert 'refresh_token: previousRefresh' in text
    # 登出要用刷新后的最新 access token，而不是页面加载时的旧变量。
    assert "localStorage.getItem(TOKEN_KEY) || token" in text


def test_settings_delete_account_clears_refresh_token() -> None:
    text = _read("settings.js")
    assert 'localStorage.removeItem("fridgechef_refresh_token")' in text


def test_login_and_register_responses_carry_refresh_token() -> None:
    from app.schemas import TokenResponse

    fields = TokenResponse.model_fields
    assert "refresh_token" in fields
    assert fields["refresh_token"].default is None
