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
    assert client.get("/static/recipe.js").status_code == 200
    assert client.get("/static/recipe.css").status_code == 200


def test_chat_links_to_recipe_page() -> None:
    html = client.get("/ui").text
    assert 'href="/ui/recipe/1"' in html
    assert "菜谱步骤朗读" in html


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
