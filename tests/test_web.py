"""T-81 验收：实时联网搜索 / 公开网页正文 / SSRF 防护 / 搜索接口。"""

import socket
from collections.abc import Generator

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.services import web as web_service
from app.services.tools import execute_tool

SEARCH_HTML = """<!doctype html><html><body><ol id="b_results">
<li class="b_algo" data-id="1">
  <h2><a href="https://example.com/tomato-egg">番茄炒蛋的热量是多少</a></h2>
  <div class="b_caption"><p>一份番茄炒蛋约 <strong>200 kcal</strong>。</p></div>
</li>
<li class="b_algo" data-id="2">
  <h2><a href="https://example.org/second">第二个结果</a></h2>
  <p>摘要二 <a href="https://example.org/second">阅读更多</a></p>
</li>
</ol></body></html>"""

HTML = """<!doctype html><html><head><title>番茄炒蛋做法</title>
<script>evil_script()</script></head><body>
<nav>首页 导航</nav>
<main><h1>番茄炒蛋</h1><p>先炒鸡蛋。</p><p>再下番茄。</p></main>
<footer>页脚版权</footer></body></html>"""


def _public_dns(monkeypatch) -> None:
    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host == "example.com":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(web_service.socket, "getaddrinfo", fake_getaddrinfo)


def test_search_web_parses_bing_html() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["host"] = request.url.host
        seen["q"] = request.url.params.get("q")
        seen["setlang"] = request.url.params.get("setlang")
        return httpx.Response(
            200, content=SEARCH_HTML.encode("utf-8"), headers={"content-type": "text/html"}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = web_service.search_web("番茄炒蛋 热量", max_results=1, client=client)
    assert seen == {"host": "cn.bing.com", "q": "番茄炒蛋 热量", "setlang": "zh-cn"}
    assert result["engine"] == "bing_web"
    assert result["count"] == 1
    assert result["results"][0]["title"] == "番茄炒蛋的热量是多少"
    assert result["results"][0]["url"] == "https://example.com/tomato-egg"
    assert "200 kcal" in result["results"][0]["snippet"]
    assert len(result["results"]) == 1
    # max_results=1 时不应解析第二条
    result2 = web_service._parse_bing_html(SEARCH_HTML, 2)
    assert result2[1]["title"] == "第二个结果"
    assert "阅读更多" not in result2[1]["snippet"]
    assert result["fetched_at"]


def test_search_web_rejects_empty() -> None:
    with pytest.raises(web_service.WebError):
        web_service.search_web("   ")


def test_fetch_webpage_extracts_clean_text(monkeypatch) -> None:
    _public_dns(monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "example.com"
        return httpx.Response(
            200, text=HTML,
            headers={"content-type": "text/html; charset=utf-8"},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = web_service.fetch_webpage("https://example.com/recipe", client=client, max_chars=100)
    assert result["title"] == "番茄炒蛋做法"
    assert "先炒鸡蛋" in result["content"] and "再下番茄" in result["content"]
    assert "evil_script" not in result["content"]
    assert "首页 导航" not in result["content"]
    assert "页脚版权" not in result["content"]
    assert result["truncated"] is (len(result["content"]) >= 100)
    assert result["fetched_at"]


def test_ssrf_blocked_for_private_and_schemes() -> None:
    for url in [
        "http://127.0.0.1:8000/",
        "http://localhost/",
        "http://[::1]/",
        "http://10.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "ftp://example.com/a",
    ]:
        with pytest.raises(web_service.WebError):
            web_service._validate_url(url)


def test_redirect_to_private_is_blocked(monkeypatch) -> None:
    _public_dns(monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "example.com":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})
        raise AssertionError("不应请求内网地址")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(web_service.WebError):
            web_service.fetch_webpage("https://example.com/redirect", client=client)


@pytest.fixture()
def client_ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_web_search_api(client_ctx, monkeypatch) -> None:
    client = client_ctx
    assert client.get("/api/web/search", params={"query": "x"}).status_code == 401
    reg = client.post("/api/auth/register", json={"username": "联网测试", "password": "secret123"})
    headers = {"Authorization": "Bearer " + reg.json()["access_token"]}

    monkeypatch.setattr(
        web_service, "search_web",
        lambda query, max_results=5: {
            "query": query, "engine": "fake", "fetched_at": "now", "count": 1,
            "results": [{"title": "t", "url": "https://example.com", "snippet": "s"}],
        },
    )
    ok = client.get("/api/web/search", params={"query": "番茄"}, headers=headers)
    assert ok.status_code == 200
    assert ok.json()["query"] == "番茄"
    assert ok.json()["results"][0]["url"] == "https://example.com"

    def boom(query, max_results=5):
        raise web_service.WebError("联网搜索失败")

    monkeypatch.setattr(web_service, "search_web", boom)
    bad = client.get("/api/web/search", params={"query": "番茄"}, headers=headers)
    assert bad.status_code == 502
    assert "联网搜索失败" in bad.json()["detail"]


def test_agent_web_tools_wrap_errors(monkeypatch) -> None:
    monkeypatch.setattr(
        web_service, "search_web",
        lambda query, max_results=5: {"count": 0, "results": [], "query": query},
    )
    ok = execute_tool("web_lookup", {"query": "x"}, current_user=None, session=None)
    assert ok["count"] == 0
    assert ok["mode"] == "search"

    def boom(*args, **kwargs):
        raise web_service.WebError("被拦截")

    monkeypatch.setattr(web_service, "search_web", boom)
    bad = execute_tool("web_lookup", {"query": "x"}, current_user=None, session=None)
    assert "联网搜索失败" in bad["error"]
