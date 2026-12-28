"""T-06 验收：FastAPI 骨架 + /api/health。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_returns_ok() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_docs_available() -> None:
    response = client.get("/docs")
    assert response.status_code == 200
    assert "/static/swagger-ui/swagger-ui-bundle.js" in response.text
    assert "cdn.jsdelivr.net" not in response.text


def test_swagger_assets_are_local() -> None:
    js = client.get("/static/swagger-ui/swagger-ui-bundle.js")
    css = client.get("/static/swagger-ui/swagger-ui.css")
    assert js.status_code == 200
    assert css.status_code == 200
    assert len(js.content) > 100_000


def test_redoc_redirects_to_docs() -> None:
    response = client.get("/redoc", follow_redirects=False)
    assert response.status_code == 307


def test_root_points_to_docs() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["docs"] == "/docs"


def test_root_redirects_browser_to_ui_and_keeps_share_query() -> None:
    response = client.get(
        "/?sharecode=7YOC6MA6VD&shareid=abc123",
        headers={"accept": "text/html,application/xhtml+xml"},
        follow_redirects=False,
    )
    assert response.status_code == 307
    assert response.headers["location"] == "/ui?sharecode=7YOC6MA6VD&shareid=abc123"
