"""T-44 验收：今日进度 / 体重趋势页面与 API 交互契约。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_progress_page_structure_and_navigation() -> None:
    page = client.get("/ui/progress")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    for token in (
        'id="progressPage"',
        'id="progressSummary"',
        'id="calorieProgress"',
        'id="proteinProgress"',
        'id="progressDate"',
        'id="recommendBtn"',
        'id="recommendHint"',
        'id="recommendStatus"',
        'id="recommendEmpty"',
        'id="recommendList"',
        'id="mealForm"',
        'id="recipeSelect"',
        'id="mealType"',
        'id="servings"',
        'id="mealSubmit"',
        'id="mealList"',
        'id="mealEmpty"',
        'id="weightForm"',
        'id="weightInput"',
        'id="weightSubmit"',
        'id="latestWeight"',
        'id="weightChange"',
        'id="weightTarget"',
        'id="weightChart"',
        'id="weightChartDesc"',
        'id="weightHistory"',
        "/static/progress.css",
        "/static/progress.js",
    ):
        assert token in page.text
    assert 'href="/ui/fitness?tab=profile"' in page.text
    assert "/static/app-nav.js" in page.text
    assert "FridgeChef 需要联网才能使用" in page.text
    assert "营养数据为估算，仅供参考，不构成医疗建议。" in page.text
    assert "营养数据为估算，仅供参考，不构成医疗建议。" in client.get("/ui/recipe/1").text
    for path in ("/static/progress.css", "/static/progress.js"):
        assert client.get(path).status_code == 200

    chat = client.get("/ui").text
    for href in ("/ui/health", "/ui/fitness", "/ui/recipes", "/ui/health-rules", "/ui/settings"):
        assert f'href="{href}"' in chat
    assert 'href="/ui/tools"' not in chat
    assert 'href="/ui/progress"' not in chat


def test_progress_script_wires_meal_progress_weight_and_chart() -> None:
    script = client.get("/static/progress.js").text
    for token in (
        'api("/api/fitness/progress")',
        'api("/api/fitness/meals?date="',
        'api("/api/fitness/meals"',
        'method: "POST"',
        'method: "DELETE"',
        'api("/api/fitness/weight?limit=30")',
        'api("/api/fitness/weight"',
        'api("/api/recipes")',
        'api("/api/recipes/recommend"',
    ):
        assert token in script
    for token in (
        "calories.remaining",
        "protein.remaining",
        "createElementNS",
        "weightChartLine",
        "weightChartPoints",
        "weightChartDesc",
        "distance_to_target_kg",
        "trend_direction",
        "比上次",
        "距目标还有",
        "已记下这餐，今日进度已更新。",
        "撤销",
        "window.location.search",
        "先完善健身档案",
        "目标匹配",
        "匹配食材",
        "缺少食材",
        "预计用时",
    ):
        assert token in script
    assert "chart-point" in client.get("/static/progress.css").text.replace("\n", "")


def test_recipe_page_can_prefill_meal_form() -> None:
    html = client.get("/ui/recipe/1").text
    assert 'id="logMealLink"' in html
    assert "记一餐，更新今日进度" in html
    script = client.get("/static/recipe.js").text
    assert '"/ui/health?tab=today&recipe="' in script
    assert "logMealLink.hidden = false" in script
