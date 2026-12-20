"""SDD V1.0 前端入口：拍照识别页、慢病规则页、进度扩展、月报与菜谱替换面板。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_sdd_tools_page_and_script_contract() -> None:
    page = client.get("/ui/tools")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    for token in (
        'id="ocrPhoto"', 'id="ocrServing"', 'id="ocrMealType"', 'id="ocrBtn"', 'id="ocrResult"',
        'id="ocrSaveBtn"', 'id="freshPhoto"', 'id="freshBtn"', 'id="freshSaveBtn"',
        'id="videoFile"', 'id="videoBtn"', 'id="videoResult"', 'id="videoSaveBtn"',
        'id="mealPhoto"', 'id="mealPhotoBtn"', 'id="mealPhotoSaveBtn"',
        "/static/tools.js", "/static/sdd.css", "/static/app-nav.js",
    ):
        assert token in page.text, token
    script = client.get("/static/tools.js").text
    for token in ("/api/vision/ocr", "/api/vision/freshness", "/api/vision/video-meal", "/api/vision/meal-photo",
                  "/api/fitness/meals", "/api/pantry/items", "source: \"ocr\"", "source: \"video\"", "source: \"photo\""):
        assert token in script, token
    assert client.get("/static/sdd.css").status_code == 200


def test_sdd_health_rules_page_and_script_contract() -> None:
    page = client.get("/ui/health-rules")
    assert page.status_code == 200
    for token in ('id="chronicOptions"', 'id="saveTagsBtn"', 'id="limitsList"', 'id="orderAdvice"',
                  'id="redBlackLists"', 'id="riskReviewSummary"', 'id="riskReviewDays"',
                  "/static/health-rules.js", "/static/sdd.css"):
        assert token in page.text, token
    script = client.get("/static/health-rules.js").text
    for token in ("/api/medical/rules", "/api/medical/chronic-tags", "/api/medical/red-black-list",
                  "/api/medical/risk-review", "红榜", "黑榜", "exceeded_days", "meal_order_advice"):
        assert token in script, token


def test_sdd_progress_report_recipe_ui_hooks() -> None:
    progress = client.get("/ui/progress").text
    for token in ('id="sddProgressCard"', 'id="sddMacros"', 'id="sddWarnings"', 'id="sddBalance"',
                  'id="workoutName"', 'id="workoutMinutes"', 'id="workoutSubmit"', 'id="workoutList"',
                  'id="mealPlanCard"', 'id="planTrainingBtn"', 'id="planWeekBtn"',
                  "/static/sdd-progress.js", "/static/sdd.css"):
        assert token in progress, token
    pjs = client.get("/static/sdd-progress.js").text
    for token in ('/api/fitness/workouts', '/api/fitness/meal-plan', 'day_type=', 'scope='):
        assert token in pjs, token

    report = client.get("/ui/report").text
    for token in ('id="monthlyMonth"', 'id="monthlyBtn"', 'id="monthlyNumbers"', "/static/report-plus.js", "/static/sdd.css"):
        assert token in report, token
    rjs = client.get("/static/report-plus.js").text
    assert "/api/fitness/report/monthly" in rjs and "/api/medical/risk-review" in rjs

    recipe = client.get("/ui/recipe/1").text
    for token in ('id="replacePanel"', 'id="replaceIngredient"', 'id="replaceWith"',
                  'id="replacePreviewBtn"', 'id="replaceResult"', "/static/recipe-replace.js"):
        assert token in recipe, token
    replace_js = client.get("/static/recipe-replace.js").text
    assert "/replace-ingredient" in replace_js and "calorie_change_pct" in replace_js

    nav = client.get("/static/app-nav.js").text
    assert '/ui/tools' in nav and '/ui/health-rules' in nav
    chat = client.get("/ui").text
    assert 'href="/ui/tools"' in chat and 'href="/ui/health-rules"' in chat


def test_sdd_ws_speak_text_uses_server_speak_text() -> None:
    chat_js = client.get("/static/chat.js").text
    assert "reply.speak_text || reply.answer || \"\"" in chat_js
