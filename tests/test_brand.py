"""品牌中文名：好好吃饭（只留一个名字，不带英文缩写与副标题）。"""

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.services.prompt_registry import PROMPT_FILE

client = TestClient(app)
ROOT = Path(__file__).resolve().parents[1]
OLD_NAME = "冰箱清道夫"
NEW_NAME = "好好吃饭"
RETIRED_NAME = "健康饮食管家"


def test_new_brand_in_ui_pages() -> None:
    for url in ("/ui", "/ui/health", "/ui/fitness", "/ui/recipes", "/ui/settings", "/ui/profile", "/ui/recipe/1"):
        html = client.get(url).text
        assert NEW_NAME in html
        assert OLD_NAME not in html
        assert RETIRED_NAME not in html
        assert ">FC<" not in html
    for asset in ("/static/app-nav.js", "/static/meal-plan-card.js"):
        text = client.get(asset).text
        assert ">FC<" not in text
        assert "FRIDGECHEF" not in text
        assert RETIRED_NAME not in text
    settings_script = client.get("/static/settings.js").text
    assert '"FC"' not in settings_script
    assert "fridgechef-data-" not in settings_script


def test_new_brand_in_openapi_and_prompt() -> None:
    assert NEW_NAME in client.get("/openapi.json").json()["info"]["description"]
    prompt = PROMPT_FILE.read_text(encoding="utf-8")
    assert NEW_NAME in prompt
    assert OLD_NAME not in prompt
    assert RETIRED_NAME not in prompt


def test_new_brand_in_docs() -> None:
    for name in ("README.md", "docs/01-规格说明书.md", "docs/02-技术设计文档.md", "docs/03-任务清单.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert NEW_NAME in text
        # 变更记录里会保留旧名作为历史，所以只看文档头部现在展示的项目名。
        assert OLD_NAME not in "\n".join(text.splitlines()[:6])
