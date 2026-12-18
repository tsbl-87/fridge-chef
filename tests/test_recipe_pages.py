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
        'id="pantryList"',
        'id="pantryEmpty"',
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
    assert "冰箱里有的" in page.text
    assert "冰箱里没有的，也可以写" in page.text
    assert "预览并调整" in page.text
    assert "营养数据为估算，仅供参考，不构成医疗建议。" in page.text
    assert 'href="/ui/my-recipes"' in page.text

    script = client.get("/static/create-recipe.js").text
    for token in (
        'api("/api/pantry/items")',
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
        'href="/ui/recipes/new"',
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
    assert 'href="/ui/recipes/new"' in chat
    assert 'href="/ui/my-recipes"' in chat
    for path in (
        "/static/recipes.css",
        "/static/create-recipe.js",
        "/static/my-recipes.js",
    ):
        assert client.get(path).status_code == 200


def test_profile_page_has_dietary_restrictions_and_medical_note_fields() -> None:
    page = client.get("/ui/profile").text
    for token in ('id="allergens"', 'id="dietary_restrictions"', 'id="medical_notes"'):
        assert token in page
    script = client.get("/static/profile.js").text
    for token in ("profile.allergens", "profile.dietary_restrictions", "profile.medical_notes"):
        assert token in script
