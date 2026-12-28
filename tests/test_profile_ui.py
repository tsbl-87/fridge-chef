"""T-38 验收：健身档案页 + 目标结果展示静态契约。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_profile_page_and_controls() -> None:
    page = client.get("/ui/profile")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    for token in (
        "健身档案",
        'id="profileForm"',
        'name="sex"',
        'name="age"',
        'name="height_cm"',
        'name="weight_kg"',
        'name="activity_level"',
        'id="goalSummary"',
        'id="goalSummaryDetail"',
        'id="sceneSummary"',
        'id="targetsCard"',
        'id="calorieTarget"',
        'id="saveStatus"',
        'id="retryBtn"',
        "/static/profile.js",
    ):
        assert token in page.text
    assert 'name="direction"' not in page.text
    assert 'name="fitness_goals"' not in page.text
    assert 'id="primaryGoal"' not in page.text
    assert 'id="fitnessGoalsPanel"' not in page.text
    assert 'id="defaultProfileNote"' not in page.text
    assert "初始参考值" not in page.text
    assert 'href="/ui?prompt=我要选择健身目标"' not in page.text
    assert "去聊天里改" not in page.text
    assert client.get("/static/profile.js").status_code == 200
    assert client.get("/static/profile.css").status_code == 200


def test_chat_sidebar_links_to_profile_page() -> None:
    html = client.get("/ui").text
    assert 'href="/ui/fitness"' in html
    assert 'href="/ui/profile"' not in html
    assert "更多工具" not in html
    assert "健身" in html
    assert 'data-prompt="我要选择健身目标"' in html
    assert 'data-prompt="我要切换到医疗健康模式"' in html


def test_profile_script_contract() -> None:
    js = client.get("/static/profile.js").text
    for token in (
        "fetch(\"/api/profile\"",
        "method: \"PUT\"",
        "fillProfile",
        "renderTargets",
        "calorie_target_kcal",
        "protein_target_g",
        "mode_adjust_kcal",
        "adjusted_to_safety_floor",
        "target_weight_kg",
        "goalSummary",
        "fitness_goals",
        "fitness_scene",
        "主目标",
        "医疗健康",
        "已保存，目标已更新。",
        "重新加载",
    ):
        assert token in js
    chat_js = client.get("/static/chat.js").text
    assert "applyPromptFromUrl" in chat_js
