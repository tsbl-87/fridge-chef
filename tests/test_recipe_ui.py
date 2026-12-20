"""T-22 验收：菜谱详情页 + 步骤逐条 TTS 静态契约。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_recipe_page_and_assets() -> None:
    page = client.get("/ui/recipe/1")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    assert "菜谱详情" in page.text
    assert "/static/recipe.js" in page.text
    assert "开始朗读" in page.text
    assert "stepsList" in page.text and "ttsStatus" in page.text
    assert 'id="favoriteBtn"' in page.text
    assert "我的收藏" not in page.text
    assert 'href="/ui/favorites"' not in page.text
    assert client.get("/static/recipe.js").status_code == 200
    assert client.get("/static/recipe.css").status_code == 200


def test_chat_more_tools_recipe_link_removed_but_page_still_served() -> None:
    html = client.get("/ui").text
    assert 'href="/ui/recipe/1"' not in html
    assert "更多工具" not in html
    assert client.get("/ui/recipe/1").status_code == 200


def test_tts_state_contract_in_script() -> None:
    js = client.get("/static/recipe.js").text
    for token in (
        "SpeechSynthesisUtterance",
        "speechSynthesis",
        "synth.pause()",
        "synth.resume()",
        "synth.cancel()",
        "做完了",
        "is-reading",
        "nextStep",
        "继续",
        "当前第 ",
    ):
        assert token in js


def test_recipe_steps_auto_play_on_entry_contract() -> None:
    js = client.get("/static/recipe.js").text
    assert "autoStartReadingIfEnabled" in js
    assert "if (!supportsTTS || !steps.length || !ttsEnabled || state !== \"idle\") return false;" in js
    assert "if (!wasEnabled && ttsEnabled) autoStartReadingIfEnabled();" in js
    assert "startReading();" in js
    settings = client.get("/ui/settings").text
    assert "菜谱步骤的默认播放" in settings
    assert "进入菜谱页自动播放步骤" in settings
