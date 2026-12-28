"""T-49 验收：制定菜谱 / 我的菜谱页面结构、交互契约与入口。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_create_recipe_page_has_full_flow_controls() -> None:
    page = client.get("/ui/recipes/new")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    for token in (
        'id="createWorkspace"',
        'id="ingredientForm"',
        'id="extraIngredients"',
        'id="goalSelect"',
        'id="servingsInput"',
        'id="cuisineInput"',
        'id="generateBtn"',
        'id="generateStatus"',
        'id="recipeEditor"',
        'id="draftForm"',
        'id="draftTitle"',
        'id="draftDescription"',
        'id="draftTime"',
        'id="draftDifficulty"',
        'id="draftServings"',
        'id="draftCalories"',
        'id="draftProtein"',
        'id="draftCarbs"',
        'id="draftFat"',
        'id="draftPersonalization"',
        'id="draftNutritionNotes"',
        'id="draftReferences"',
        'id="draftResearchNote"',
        'id="draftReferenceList"',
        'id="ingredientRows"',
        'id="stepRows"',
        'id="addIngredientBtn"',
        'id="addStepBtn"',
        'id="saveBtn"',
        'id="saveStatus"',
        'id="savedActions"',
        "/static/recipes.css",
        "/static/create-recipe.js",
    ):
        assert token in page.text
    assert "想吃的 / 手边的食材" in page.text
    assert "冰箱" not in page.text
    assert "预览并调整" in page.text
    assert "营养数据为估算，仅供参考，不构成医疗建议。" in page.text
    assert 'href="/ui/recipes?tab=mine"' in page.text
    # 制定菜谱的目标允许明确选「无」：不按健身目标，仅本次生成生效。
    assert '<option value="none">无（不按健身目标）</option>' in page.text
    assert '跟随健身档案' in page.text

    script = client.get("/static/create-recipe.js").text
    for token in (
        'api("/api/recipes/generate"',
        'api("/api/recipes/custom"',
        'method: "POST"',
        "extra_ingredients: extra",
        "collectDraft",
        'setAttribute("aria-label"',
        "addStepBtn",
        "addIngredientBtn",
        'savedViewLink.href = "/ui/recipe/"',
        "生成失败，请重试",
        "personalization_note",
        "nutrition_notes",
        "draftReferenceList",
    ):
        assert token in script
    assert "/api/pantry" not in script
    assert "冰箱" not in script


def test_my_recipes_page_lists_views_and_deletes() -> None:
    page = client.get("/ui/my-recipes")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    for token in (
        'id="myLoading"',
        'id="myError"',
        'id="myContent"',
        'id="mySummary"',
        'id="myStatus"',
        'id="myEmpty"',
        'id="recipeList"',
        'id="myRetryBtn"',
        "/static/recipes.css",
        "/static/my-recipes.js",
        'href="/ui/recipes?tab=create"',
    ):
        assert token in page.text
    assert "营养数据为估算，仅供参考，不构成医疗建议。" in page.text

    script = client.get("/static/my-recipes.js").text
    for token in (
        'api("/api/recipes/mine")',
        'api("/api/recipes/" + encodeURIComponent(id)',
        'method: "DELETE"',
        "window.confirm",
        "自定义",
        "AI 生成",
        '/ui/recipe/',
    ):
        assert token in script


def test_chat_header_links_to_recipe_pages_and_assets_are_served() -> None:
    chat = client.get("/ui").text
    assert 'href="/ui/recipes"' in chat
    assert 'href="/ui/recipes/new"' not in chat
    assert 'href="/ui/my-recipes"' not in chat
    assert 'href="/ui/favorites"' not in chat
    assert "更多工具" not in chat
    assert client.get("/ui/recipes/new", follow_redirects=False).status_code == 307
    assert client.get("/ui/my-recipes", follow_redirects=False).status_code == 307
    assert client.get("/ui/favorites", follow_redirects=False).status_code == 307
    assert client.get("/ui/recipes").status_code == 200
    for path in (
        "/static/recipes.css",
        "/static/create-recipe.js",
        "/static/my-recipes.js",
    ):
        assert client.get(path).status_code == 200


def test_profile_page_has_dietary_fields_but_not_medical_case_fields() -> None:
    page = client.get("/ui/profile").text
    for token in ('id="allergens"', 'id="dietary_restrictions"'):
        assert token in page
    assert 'id="medical_notes"' not in page
    script = client.get("/static/profile.js").text
    for token in ("profile.allergens", "profile.dietary_restrictions"):
        assert token in script
    assert "profile.medical_notes" not in script


def test_favorites_page_groups_notes_and_detail_favorite_control() -> None:
    page = client.get("/ui/favorites")
    assert page.status_code == 200
    for token in (
        'id="favoritesLoading"',
        'id="favoritesContent"',
        'id="favoriteGroups"',
        'id="groupForm"',
        'id="groupName"',
        'id="groupSubmit"',
        'id="favoritesList"',
        'id="favoritesEmpty"',
        'id="favoritesStatus"',
        "/static/favorites.js",
    ):
        assert token in page.text
    script = client.get("/static/favorites.js").text
    for token in (
        'api("/api/recipes/favorites")',
        'api("/api/recipes/favorites/groups")',
        'method: "PATCH"',
        'method: "DELETE"',
        "data-unfavorite",
        "data-delete-dish",
        "改备注 / 分组",
        "新建分组",
    ):
        assert token in script

    recipe_page = client.get("/ui/recipe/1").text
    assert 'id="favoriteBtn"' in recipe_page
    assert 'id="favoriteStatus"' in recipe_page
    assert 'href="/ui/favorites"' not in recipe_page
    assert "我的收藏" not in recipe_page
    recipe_script = client.get("/static/recipe.js").text
    assert "/favorite" in recipe_script
    assert "已收藏" in recipe_script and "取消收藏" in recipe_script
