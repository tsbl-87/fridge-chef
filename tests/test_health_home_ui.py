"""健康饮食管家首页：侧栏壳、模式切换、移动抽屉与健康文案的静态契约。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_home_uses_sidebar_app_shell() -> None:
    html = client.get("/ui").text
    for token in (
        'class="app-shell"',
        'id="appSidebar"',
        'id="sidebarToggleBtn"',
        'id="sidebarBackdrop"',
        'class="mode-switch"',
        'data-chat-mode="chat"',
        'data-chat-mode="plan"',
        'id="topbarNewChatBtn"',
        'id="voiceLabel"',
        'class="more-prompts"',
    ):
        assert token in html
    for old in ("class=\"site-header\"", "class=\"page-shell\"", "把冰箱里的剩菜，变成今晚的一桌饭。"):
        assert old not in html
    assert "健康总览" in html and "我的收藏" in html


def test_health_home_script_handles_modes_and_mobile_sidebar() -> None:
    js = client.get("/static/chat.js").text
    for token in (
        "setSidebarOpen",
        "setChatMode",
        "sidebar-open",
        "sidebarBackdrop.hidden",
        "topbarNewChatBtn",
        "voiceLabel",
        'querySelectorAll("[data-prompt]")',
    ):
        assert token in js


def test_health_home_css_has_sidebar_states_and_safe_mobile_layout() -> None:
    css = client.get("/static/chat.css").text
    for token in (
        ".app-sidebar",
        "grid-template-columns: 248px minmax(0, 1fr)",
        "@media (max-width: 900px)",
        ".sidebar-open .app-sidebar",
        ".composer:focus-within",
        "prefers-reduced-motion",
    ):
        assert token in css
