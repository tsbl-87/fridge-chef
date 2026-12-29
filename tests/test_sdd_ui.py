"""SDD V1.0 前端入口：拍照识别页、慢病规则页、进度扩展、月报与菜谱替换面板。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_sdd_tools_page_and_script_contract() -> None:
    page = client.get("/ui/health?tab=tools")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    for token in (
        'id="ocrPhoto"', 'id="ocrServing"', 'id="ocrMealType"', 'id="ocrBtn"', 'id="ocrResult"',
        'id="ocrSaveBtn"', 'id="freshPhoto"', 'id="freshBtn"',
        'id="videoFile"', 'id="videoBtn"', 'id="videoResult"', 'id="videoSaveBtn"',
        'id="mealPhoto"', 'id="mealPhotoBtn"', 'id="mealPhotoSaveBtn"',
        'id="visionConsent"', 'id="ocrEditName"', 'id="ocrEditMealType"',
        'id="ocrEditServing"', 'id="ocrEditCalories"', 'id="ocrEditProtein"',
        'id="ocrEditCarbs"', 'id="ocrEditFat"', 'id="ocrEditSodium"',
        'id="ocrEditAddedSugar"', 'id="videoEditName"',
        'id="videoEditMealType"', 'id="videoEditServings"', 'id="videoEditCalories"',
        'id="videoEditProtein"', 'id="videoEditCarbs"', 'id="videoEditFat"',
        'id="mealPhotoEditName"', 'id="mealPhotoEditMealType"',
        'id="mealPhotoEditServings"', 'id="mealPhotoEditCalories"',
        'id="mealPhotoEditProtein"', 'id="mealPhotoEditCarbs"',
        'id="mealPhotoEditFat"', 'id="mealPhotoEditSodium"',
        'id="mealPhotoEditAddedSugar"', "第三方视觉模型处理", "保存前可核对/修改",
        'class="skip-link"', 'id="mainContent"',
        "/static/tools.js", "/static/sdd.css", "/static/app-nav.js",
    ):
        assert token in page.text, token
    for removed in ('freshSaveBtn', 'freshEditName', 'freshEditQty', 'freshEditUnit', 'freshAddToPantry'):
        assert removed not in page.text, removed
    script = client.get("/static/tools.js").text
    for token in (
        "/api/vision/ocr", "/api/vision/freshness", "/api/vision/video-meal", "/api/vision/meal-photo",
        "/api/fitness/meals", 'source: "ocr"', 'source: "video"', 'source: "photo"',
        "visionConsent", "requireConsent", "readNumber", "ocrEditSodium",
        "videoEditServings", "mealPhotoEditServings",
    ):
        assert token in script, token
    assert "/api/pantry" not in script
    assert "freshSaveBtn" not in script
    assert client.get("/static/sdd.css").status_code == 200


def test_sdd_health_rules_page_and_script_contract() -> None:
    page = client.get("/ui/health-rules")
    assert page.status_code == 200
    for token in (
        'id="chronicOptions"', 'id="caseNotes"', 'id="saveTagsBtn"', 'id="limitsList"', 'id="orderAdvice"',
        'id="redBlackLists"', 'id="riskReviewSummary"', 'id="riskReviewDays"',
        'role="region"', 'tabindex="0"', 'aria-label="最近 7 天慢病风险明细"',
        'id="riskReviewScrollHint"', 'class="skip-link"', 'id="mainContent"',
        'id="casePhoto"', 'id="casePhotoConsent"', 'id="caseExtractBtn"',
        'id="casePhotoPreview"', 'id="caseManualFields"', 'id="showManualCaseBtn"',
        "/static/health-rules.js", "/static/sdd.css",
        "病例录入", "病例说明 / 医嘱饮食说明",
    ):
        assert token in page.text, token
    script = client.get("/static/health-rules.js").text
    for token in (
        "/api/medical/rules", "/api/medical/chronic-tags", "/api/medical/red-black-list",
        "/api/medical/risk-review", "红榜", "黑榜", "exceeded_days", "meal_order_advice",
        "sdd-food-item", "sdd-food-reason", "conflicts", "多病共存提示",
        'medical_notes: caseNotes.value', "病例已保存。",
        "/api/vision/medical-record", "casePhotoConsent", "caseManualFields",
    ):
        assert token in script, token


def test_sdd_progress_report_recipe_ui_hooks() -> None:
    progress = client.get("/ui/progress").text
    for token in (
        'id="sddProgressCard"', 'id="sddMacros"', 'id="sddWarnings"', 'id="sddBalance"',
        'id="workoutName"', 'id="workoutMinutes"', 'id="workoutSubmit"', 'id="workoutList"',
        'id="mealPlanCard"', 'id="planTrainingBtn"', 'id="planWeekBtn"',
        'id="workoutForm"', 'id="dayTypeHint"', 'data-day-type="rest"',
        'data-day-type="training"', 'aria-pressed="false"',
        "训练日 / 休息日仅健身方向可选；当前方向按普通日目标显示。",
        "/static/sdd-progress.js", "/static/sdd.css",
    ):
        assert token in progress, token
    pjs = client.get("/static/sdd-progress.js").text
    for token in (
        '/api/fitness/workouts', '/api/fitness/meal-plan', 'day_type=', 'scope=',
        "AbortController", "mealPlanSeq", "aria-busy", "aria-pressed",
        "确认删除", "已保留上一次生成的餐单",
    ):
        assert token in pjs, token
    assert "训练日 / 休息日仅健身方向可选；当前方向按普通日目标显示。" not in pjs

    report = client.get("/ui/report").text
    for token in (
        'id="monthlyMonth"', 'id="monthlyBtn"', 'id="monthlyNumbers"',
        'id="monthlyShownMonth"', 'id="monthlyReportSection"', 'type="text"',
        'maxlength="7"', 'aria-busy="false"', "/static/report-plus.js", "/static/sdd.css",
    ):
        assert token in report, token
    rjs = client.get("/static/report-plus.js").text
    assert "/api/fitness/report/monthly" in rjs and "/api/medical/risk-review" in rjs
    for token in ("AbortController", "validateMonth", "keydown", "当前仍显示", "lastSuccessMonth", "aria-busy"):
        assert token in rjs, token

    recipe = client.get("/ui/recipe/1").text
    for token in (
        'id="replacePanel"', 'id="replaceIngredient"', 'id="replaceWith"',
        'id="replacePreviewBtn"', 'id="replaceResult"', 'id="replaceSaveBtn"',
        "/static/recipe-replace.js", 'class="skip-link"', 'id="mainContent"',
    ):
        assert token in recipe, token
    replace_js = client.get("/static/recipe-replace.js").text
    for token in (
        "/replace-ingredient", "calorie_change_pct", "输入已变化，请重新预览。",
        "invalidatePreview", "pendingMatches", "requestSeq",
    ):
        assert token in replace_js, token

    nav = client.get("/static/app-nav.js").text
    # 顶层只保留合并后的工作区，不再出现旧的八个入口。
    assert "/ui/tools" not in nav and "/ui/health-rules" in nav and "appMobileNav" in nav
    assert '["/ui/tools", "识图与录入"]' not in nav
    for old in ("/ui/progress", "/ui/report", "/ui/shopping", "/ui/profile",
                "/ui/favorites", "/ui/my-recipes", "/ui/recipes/new", "/ui/recipe/1"):
        assert f'["{old}",' not in nav, old
    nav_css = client.get("/static/app-nav.css").text
    assert ".app-mobile-nav" in nav_css and "max-width: 1023px" in nav_css
    chat = client.get("/ui").text
    assert 'href="/ui/tools"' not in chat and 'href="/ui/health-rules"' in chat


def test_sdd_ws_speak_text_uses_server_speak_text() -> None:
    chat_js = client.get("/static/chat.js").text
    assert 'reply.speak_text || reply.answer || ""' in chat_js


def test_sdd_shared_accessibility_i18n_and_style_contracts() -> None:
    pages = (
        "/ui", "/ui/progress", "/ui/report", "/ui/recipe/1", "/ui/health?tab=tools", "/ui/health-rules",
        "/ui/profile", "/ui/shopping", "/ui/settings", "/ui/recipes/new",
        "/ui/my-recipes", "/ui/favorites",
    )
    for path in pages:
        html = client.get(path).text
        assert 'class="skip-link"' in html, path
        assert 'id="mainContent"' in html, path
        assert 'tabindex="-1"' in html, path
    css = client.get("/static/sdd.css").text
    for token in (
        "minmax(min(300px, 100%), 1fr)", "#sddProgressCard", "#mealPlanCard",
        "#monthlyReportSection", "#replacePanel", "min-height: 44px",
        "font-size: 1rem", "font-size: 16px", "#6f8375", ".sdd-food-reason",
        "aria-pressed", ".sdd-table-wrap", ".sdd-options label",
    ):
        assert token in css, token
    gate_js = client.get("/static/online-gate.js").text
    for token in ('fetch("/api/connectivity"', "dataset.connectivity", 'addEventListener("offline"'):
        assert token in gate_js, token
    for forbidden in ("inert", "trapTab", "gate.hidden"):
        assert forbidden not in gate_js, forbidden
    i18n = client.get("/static/i18n.js").text
    for token in (
        '"跳到主要内容"', '"识图与录入"', '"慢病规则"', "function interpolate",
        '"输入已变化，请重新预览。"', '"跳到主要内容": "Skip to main content"',
    ):
        assert token in i18n, token
