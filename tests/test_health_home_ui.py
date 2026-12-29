"""健康饮食管家首页：侧栏壳、模式切换、移动抽屉与健康文案的静态契约。"""

from pathlib import Path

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
        'data-direction="fitness"',
        'data-direction="healthy"',
        'data-direction="medical"',
        'id="topbarNewChatBtn"',
        'id="voiceLabel"',
        'class="more-prompts"',
    ):
        assert token in html
    for old in ("class=\"site-header\"", "class=\"page-shell\"", "把冰箱里的剩菜，变成今晚的一桌饭。"):
        assert old not in html
    assert 'href="/ui/health"' in html and 'href="/ui/recipes"' in html
    for old in ('href="/ui/progress"', 'href="/ui/report"', 'href="/ui/shopping"',
                'href="/ui/favorites"', 'href="/ui/my-recipes"', 'href="/ui/recipes/new"',
                'href="/ui/profile"'):
        assert old not in html, old


def test_health_home_script_handles_modes_and_mobile_sidebar() -> None:
    js = client.get("/static/chat.js").text
    for token in (
        "setSidebarOpen",
        "setDirectionTabs",
        "chooseDirection",
        "sidebar-open",
        "sidebarBackdrop.hidden",
        "topbarNewChatBtn",
        "voiceLabel",
        'closest("[data-prompt]")',
        "loadHomeSuggestions",
        "renderQuickPrompts",
        "prefers-reduced-motion",
    ):
        assert token in js


def test_shared_sidebar_links_every_function_page_instead_of_chat_prompts() -> None:
    script = client.get("/static/app-nav.js").text
    for href, label in (
        ("/ui", "新对话"),
        ("/ui/health", "医疗健康"),
        ("/ui/fitness", "健身"),
        ("/ui/recipes", "菜谱"),
        ("/ui/health-rules", "病例录入"),
        ("/ui/settings", "设置"),
    ):
        assert f'["{href}", "{label}"]' in script, href
    for href in (
        "/ui/progress", "/ui/report", "/ui/shopping", "/ui/profile",
        "/ui/recipes/new", "/ui/my-recipes", "/ui/favorites",
    ):
        assert f'["{href}",' not in script, href
    assert 'link("/ui?prompt=' not in script
    assert 'link("/ui/pantry"' not in script
    assert "减脂怎么办" not in script
    assert "app-nav-more" not in script


def test_chat_sidebar_uses_doctor_and_muscle_navigation_icons() -> None:
    html = client.get("/ui").text
    assert 'id="icon-doctor"' in html and 'id="icon-muscle"' in html
    assert 'id="icon-overview"' not in html and 'id="icon-user"' not in html
    health = html.split('href="/ui/health"', 1)[1].split("</a>", 1)[0]
    fitness = html.split('href="/ui/fitness"', 1)[1].split("</a>", 1)[0]
    assert "#icon-doctor" in health and "<span>医疗健康</span>" in health
    assert "#icon-muscle" in fitness and "<span>健身</span>" in fitness
    assert "#icon-user" not in fitness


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


def test_non_chat_pages_keep_shared_base_stylesheet() -> None:
    for url in (
        "/ui/recipe/1",
        "/ui/profile",
        "/ui/progress",
        "/ui/health",
        "/ui/fitness",
        "/ui/recipes",
        "/ui/settings",
        "/ui/favorites",
        "/ui/recipes/new",
        "/ui/my-recipes",
    ):
        html = client.get(url).text
        assert "/static/shared.css" in html
        assert "/static/chat.css" not in html
    assert client.get("/static/shared.css").status_code == 200


def test_non_chat_pages_follow_the_white_green_home_theme() -> None:
    shared = client.get("/static/shared.css").text
    assert "--paper: #ffffff;" in shared
    assert "--green: #1d6b43;" in shared
    assert "border: 1px solid var(--green);" in shared
    for name in ("shared.css", "recipe.css", "progress.css", "profile.css", "settings.css", "recipes.css"):
        css = (Path(__file__).resolve().parents[1] / "app" / "static" / name).read_text(encoding="utf-8")
        for old_beige in ("#f5f0e2", "#fffdf7", "#faf7ee", "#d5ccb6"):
            assert old_beige not in css, (name, old_beige)
    recipe_css = client.get("/static/recipe.css").text
    assert ".step-item.is-reading {\n  border-color: var(--green);\n  background: var(--green-soft);" in recipe_css
