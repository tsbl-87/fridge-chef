"""功能融合：三组页面真正合成工作区，旧地址带 tab 与查询参数跳转。"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from app.main import WORKSPACES, app

client = TestClient(app)


def test_workspace_specs_are_the_single_source_for_tabs_panels_and_scripts() -> None:
    """新增标签时必须同时登记配置、HTML 标签、面板与懒加载脚本组。"""
    for name, spec in WORKSPACES.items():
        html = client.get(f"/ui/{name}").text
        assert set(re.findall(r'data-workspace-tab="([^"]+)"', html)) == set(spec.tabs)
        assert set(re.findall(r'data-workspace-panel="([^"]+)"', html)) == set(spec.tabs)
        assert set(re.findall(r'data-workspace-script-group="([^"]+)"', html)) == set(spec.tabs)
        assert spec.default_tab in spec.tabs
        assert spec.filename.endswith(".html")


def _location(response) -> tuple[str, dict[str, list[str]]]:
    assert response.status_code == 307
    parsed = urlparse(response.headers["location"])
    return parsed.path, parse_qs(parsed.query)


def test_health_workspace_merges_today_report_and_shopping() -> None:
    page = client.get("/ui/health")
    assert page.status_code == 200
    for token in (
        'data-workspace-tab="today"', 'data-workspace-tab="week"', 'data-workspace-tab="shopping"',
        'id="panel-today"', 'id="panel-week"', 'id="panel-shopping"',
        'id="progressPage"', 'id="reportPage"', 'id="shoppingPage"',
        'id="progressRetryBtn"', 'id="reportRetryBtn"', 'id="shoppingRetryBtn"',
        "/static/workspace-tabs.js", "/static/workspace.css",
    ):
        assert token in page.text, token
    assert "FridgeChef 需要联网才能使用" in page.text
    assert page.text.count('id="offlineGate"') == 1


def test_recognition_tools_are_merged_into_health_workspace() -> None:
    page = client.get("/ui/health?tab=tools")
    assert page.status_code == 200
    for token in (
        'data-workspace-tab="tools"', 'id="panel-tools"', 'id="ocrPhoto"',
        'id="freshPhoto"', 'id="videoFile"', 'id="mealPhoto"',
        'data-workspace-script-group="tools"', "/static/tools.js",
        "/static/sdd.css", 'id="visionConsent"',
    ):
        assert token in page.text, token
    path, query = _location(client.get("/ui/tools", follow_redirects=False))
    assert path == "/ui/health" and query.get("tab") == ["tools"]
    chat = client.get("/ui").text
    assert 'href="/ui/tools"' not in chat
    nav = client.get("/static/app-nav.js").text
    assert '["/ui/tools",' not in nav


def test_fitness_workspace_merges_today_and_profile() -> None:
    page = client.get("/ui/fitness")
    assert page.status_code == 200
    for token in (
        'data-workspace-tab="today"', 'data-workspace-tab="profile"',
        'id="panel-today"', 'id="panel-profile"',
        'id="fitnessPage"', 'id="profilePage"', 'id="profileForm"',
        'id="lifecycleSection"', 'id="reminderScopeHint"',
        "/static/fitness.js", "/static/profile.js", "/static/workspace-tabs.js",
    ):
        assert token in page.text, token
    assert page.text.count('id="mainContent"') == 1
    assert page.text.count('id="offlineGate"') == 1


def test_recipes_workspace_merges_create_mine_and_favorites() -> None:
    page = client.get("/ui/recipes")
    assert page.status_code == 200
    for token in (
        'data-workspace-tab="create"', 'data-workspace-tab="mine"', 'data-workspace-tab="favorites"',
        'id="panel-create"', 'id="panel-mine"', 'id="panel-favorites"',
        'id="createWorkspace"', 'id="myContent"', 'id="favoritesContent"',
        "/static/create-recipe.js", "/static/my-recipes.js", "/static/favorites.js",
        "/static/cook-history.js", "/static/workspace-tabs.js",
    ):
        assert token in page.text, token
    assert page.text.count('id="mainContent"') == 1
    assert page.text.count('id="offlineGate"') == 1


def test_workspace_pages_have_unique_ids() -> None:
    for url in ("/ui/health", "/ui/fitness", "/ui/recipes"):
        html = client.get(url).text
        ids = re.findall(r'\bid="([^"]+)"', html)
        assert len(ids) == len(set(ids)), (url, sorted({value for value in ids if ids.count(value) > 1}))


def test_recipe_photo_picker_previews_the_selected_image() -> None:
    page = client.get("/ui/recipes")
    assert 'id="dishPhotoPreview"' in page.text
    assert 'id="dishPhotoPreviewImg"' in page.text
    assert 'alt="待识别的菜图预览"' in page.text
    script = client.get("/static/create-recipe-image.js").text
    assert "URL.createObjectURL" in script
    assert "URL.revokeObjectURL" in script
    assert "preview.hidden = false" in script
    assert "syncPreview()" in script
    assert ".file-picker-preview" in client.get("/static/shared.css").text


def test_old_addresses_redirect_to_workspace_tabs_and_keep_query() -> None:
    cases = {
        "/ui/progress": ("/ui/health", "today"),
        "/ui/report": ("/ui/health", "week"),
        "/ui/shopping": ("/ui/health", "shopping"),
        "/ui/profile": ("/ui/fitness", "profile"),
        "/ui/recipes/new": ("/ui/recipes", "create"),
        "/ui/my-recipes": ("/ui/recipes", "mine"),
        "/ui/favorites": ("/ui/recipes", "favorites"),
    }
    for old, (path, tab) in cases.items():
        location, query = _location(client.get(old, follow_redirects=False))
        assert location == path, old
        assert query["tab"] == [tab], old

    location, query = _location(
        client.get("/ui/progress?recipe=7&shareid=abc", follow_redirects=False)
    )
    assert location == "/ui/health"
    assert query["tab"] == ["today"]
    assert query["recipe"] == ["7"] and query["shareid"] == ["abc"]

    location, query = _location(client.get("/ui/report?tab=today", follow_redirects=False))
    assert location == "/ui/health" and query["tab"] == ["week"]


def test_workspace_tabs_script_keeps_other_query_parameters() -> None:
    js = client.get("/static/workspace-tabs.js").text
    for token in (
        "data-workspace-tab", "data-workspace-panel", "aria-selected",
        "pushState", "popstate", "searchParams.set(\"tab\"", "hidden",
        "ArrowRight", "ArrowLeft",
    ):
        assert token in js, token

def test_top_level_navigation_only_exposes_merged_workspaces() -> None:
    chat = client.get("/ui").text
    for href in ("/ui/health", "/ui/fitness", "/ui/recipes", "/ui/health-rules", "/ui/settings"):
        assert f'href="{href}"' in chat, href
    assert 'href="/ui/tools"' not in chat
    for old in ("/ui/progress", "/ui/report", "/ui/shopping", "/ui/profile",
                "/ui/favorites", "/ui/my-recipes", "/ui/recipes/new", "/ui/recipe/1"):
        assert f'href="{old}"' not in chat, old
    nav = client.get("/static/app-nav.js").text
    assert '["/ui/health", "医疗健康"]' in nav
    assert '["/ui/health", "健康"]' not in nav
    assert '["/ui/fitness", "健身"]' in nav
    assert '["/ui/recipes", "菜谱"]' in nav
    assert '["/ui/tools",' not in nav


def test_shared_sidebar_shows_conversation_history_on_workspace_pages() -> None:
    nav = client.get("/static/app-nav.js").text
    for token in (
        "/api/chat/conversations",
        "appConversations",
        "appConversationList",
        "appMobileConversations",
        "appMobileConversationList",
        "对话记录",
        "/ui?conversation=",
    ):
        assert token in nav, token
    nav_css = client.get("/static/app-nav.css").text
    for token in (".app-nav-conversations", ".app-nav-conversation-list", ".app-nav-conversation"):
        assert token in nav_css, token
    chat_js = client.get("/static/chat.js").text
    for token in ("requestedConversationFromUrl", 'searchParams.get("conversation")'):
        assert token in chat_js, token


def test_shared_sidebar_uses_the_same_navigation_icons_as_chat() -> None:
    nav = client.get("/static/app-nav.js").text
    chat_html = client.get("/ui").text
    icon_paths = (
        "M12 5v14M5 12h14",
        'M5 21v-1.8A5.7 5.7 0 0 1 10.7 13.5h2.6A5.7 5.7 0 0 1 19 19.2V21',
        "M12 15.5v4M10 17.5h4",
        "M12.409 13.017A5 5 0 0 1 22 15c0 3.866-4 7-9 7-4.077 0-8.153-.82-10.371-2.462-.426-.316-.631-.832-.62-1.362C2.118 12.723 2.627 2 10 2a3 3 0 0 1 3 3 2 2 0 0 1-2 2c-1.105 0-1.64-.444-2-1",
        "M15 14a5 5 0 0 0-7.584 2",
        "M9.964 6.825C8.019 7.977 9.5 13 8 15",
        "M4 12h16a8 8 0 0 1-16 0ZM8 12c0-3 8-3 8-7M6 20h12",
        "M5 20V10M12 20V4M19 20v-7M3 20h18",
    )
    for path in icon_paths:
        assert path in nav, path
        assert path in chat_html, path
    assert "app-nav-icon" in nav
    assert 'iconMarkup(href)' in nav
    css = client.get("/static/app-nav.css").text
    assert ".app-nav-icon" in css and "stroke: currentColor" in css


def test_chat_boot_hides_login_until_session_is_checked() -> None:
    html = client.get("/ui").text
    assert 'id="authBoot"' in html
    assert 'id="authPanel" class="auth-card" aria-labelledby="authHeading" hidden' in html
    assert "/static/auth-boot.js" in html and "/static/auth-boot.css" in html
    assert html.index("/static/auth-boot.js") < html.index('id="authPanel"')
    boot = client.get("/static/auth-boot.js").text
    for token in ("fridgechef_csrf", "fridgechef_token", "auth-boot-pending", 'classList.add("is-authenticated")'):
        assert token in boot, token
    css = client.get("/static/auth-boot.css").text
    for token in (
        "html.auth-boot-pending #authPanel",
        "html.auth-boot-pending .auth-boot",
        "html.auth-boot-pending #chatPanel",
        "auth-boot-spin",
    ):
        assert token in css, token
    chat_js = client.get("/static/chat.js").text
    assert chat_js.count('classList.remove("auth-boot-pending")') >= 2
    assert chat_js.count("authBoot.hidden = true") >= 2


def test_workspace_pages_render_active_tab_before_javascript() -> None:
    health = client.get("/ui/health?tab=week").text
    assert (
        'data-workspace-tab="week" href="?tab=week" '
        'aria-controls="panel-week" aria-selected="true" tabindex="0"'
    ) in health
    assert 'data-workspace-panel="week" role="tabpanel" aria-labelledby="tab-week">' in health
    assert 'data-workspace-panel="today" role="tabpanel" aria-labelledby="tab-today" hidden>' in health

    fitness = client.get("/ui/fitness?tab=profile").text
    assert 'data-workspace-panel="profile" role="tabpanel" aria-labelledby="tab-profile">' in fitness
    assert (
        'data-workspace-tab="profile" href="?tab=profile" '
        'aria-controls="panel-profile" aria-selected="true" tabindex="0"'
    ) in fitness

    recipes = client.get("/ui/recipes?tab=favorites").text
    assert 'data-workspace-panel="favorites" role="tabpanel" aria-labelledby="tab-favorites">' in recipes
    assert (
        'data-workspace-tab="favorites" href="?tab=favorites" '
        'aria-controls="panel-favorites" aria-selected="true" tabindex="0"'
    ) in recipes

    default = client.get("/ui/health").text
    assert 'data-workspace-panel="today" role="tabpanel" aria-labelledby="tab-today">' in default


def test_workspace_scripts_are_lazy_loaded_per_tab() -> None:
    health = client.get("/ui/health").text
    assert '<template data-workspace-script-group="today">' in health
    assert '<template data-workspace-script-group="week">' in health
    assert '<template data-workspace-script-group="shopping">' in health
    assert '<script src="/static/report.js"></script>' in health
    assert '<script src="/static/progress.js" defer></script>' not in health

    fitness = client.get("/ui/fitness").text
    assert '<template data-workspace-script-group="profile">' in fitness
    recipes = client.get("/ui/recipes").text
    assert '<template data-workspace-script-group="favorites">' in recipes
    assert '<template data-workspace-script-group="mine">' in recipes

    js = client.get("/static/workspace-tabs.js").text
    for token in (
        "data-workspace-script-group",
        "ensureWorkspaceScripts",
        "loadScriptSource",
        "script.async = false",
        "scriptGroupLoads",
    ):
        assert token in js, token


def test_mode_access_gates_profile_tab_and_medical_entry() -> None:
    fitness = client.get("/ui/fitness").text
    assert 'data-workspace-requires="fitness"' in fitness
    assert 'id="modeAccessNotice"' in fitness
    chat = client.get("/ui").text
    assert 'href="/ui/health-rules" data-mode-required="medical" hidden' in chat

    nav = client.get("/static/app-nav.js").text
    for token in (
        '"/ui/health-rules": "medical"',
        "data-mode-required",
        "/api/profile/direction",
        "loadModeAccess",
    ):
        assert token in nav, token
    tabs = client.get("/static/workspace-tabs.js").text
    for token in ("workspaceRequires", "/api/profile/direction", "modeAccessNotice"):
        assert token in tabs, token
    progress = client.get("/static/sdd-progress.js").text
    assert 'api("/api/profile/direction")' in progress
    assert 'api("/api/profile")' not in progress
    settings = client.get("/static/settings.js").text
    assert "健身档案只在健身对话中显示" in settings
