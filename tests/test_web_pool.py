"""T-123：web.py 同步 HTTP 共享连接池（lifespan 注入 / 显式 client 优先 / 不误关共享池）。"""

from __future__ import annotations

import socket

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import web as web_service

SEARCH_HTML = """<!doctype html><html><body><ol id="b_results">
<li class="b_algo"><h2><a href="https://example.com/tomato-egg">番茄炒蛋的热量</a></h2>
<p>一份约 200 kcal。</p></li>
</ol></body></html>"""

HTML = """<!doctype html><html><head><title>番茄炒蛋做法</title></head><body>
<main><h1>番茄炒蛋</h1><p>先炒鸡蛋。</p><p>再下番茄。</p></main></body></html>"""


def _public_dns(monkeypatch) -> None:
    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host == "example.com":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(web_service.socket, "getaddrinfo", fake_getaddrinfo)


def test_lifespan_creates_and_closes_shared_web_client() -> None:
    assert web_service.get_shared_web_client() is None
    with TestClient(app):
        shared = web_service.get_shared_web_client()
        assert shared is not None
        assert shared.is_closed is False
    assert shared.is_closed is True
    assert web_service.get_shared_web_client() is None


def test_search_web_reuses_shared_sync_client() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["host"] = request.url.host
        seen["q"] = request.url.params.get("q")
        seen["redirect"] = request.headers.get("user-agent", "")
        return httpx.Response(
            200,
            content=SEARCH_HTML.encode("utf-8"),
            headers={"content-type": "text/html"},
        )

    shared = httpx.Client(transport=httpx.MockTransport(handler))
    web_service.set_shared_web_client(shared)
    try:
        result = web_service.search_web("番茄炒蛋 热量", max_results=1)
        assert result["count"] == 1
        assert seen["host"] == "cn.bing.com"
        assert seen["q"] == "番茄炒蛋 热量"
        assert shared.is_closed is False
    finally:
        web_service.set_shared_web_client(None)
        shared.close()


def test_fetch_webpage_reuses_shared_client_and_keeps_ssrf_checks(monkeypatch) -> None:
    _public_dns(monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/redirect":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})
        return httpx.Response(
            200, text=HTML, headers={"content-type": "text/html; charset=utf-8"}
        )

    shared = httpx.Client(transport=httpx.MockTransport(handler))
    web_service.set_shared_web_client(shared)
    try:
        result = web_service.fetch_webpage("https://example.com/recipe", max_chars=100)
        assert result["title"] == "番茄炒蛋做法"
        assert "先炒鸡蛋" in result["content"]
        with pytest.raises(web_service.WebError):
            web_service.fetch_webpage("https://example.com/redirect")
        # 出错也不关共享 client。
        assert shared.is_closed is False
    finally:
        web_service.set_shared_web_client(None)
        shared.close()


def test_explicit_client_takes_precedence_over_shared() -> None:
    shared_calls: list[str] = []
    explicit_calls: list[str] = []

    def shared_handler(request: httpx.Request) -> httpx.Response:
        shared_calls.append(str(request.url))
        return httpx.Response(500)

    def explicit_handler(request: httpx.Request) -> httpx.Response:
        explicit_calls.append(str(request.url))
        return httpx.Response(
            200, content=SEARCH_HTML.encode("utf-8"), headers={"content-type": "text/html"}
        )

    shared = httpx.Client(transport=httpx.MockTransport(shared_handler))
    explicit = httpx.Client(transport=httpx.MockTransport(explicit_handler))
    web_service.set_shared_web_client(shared)
    try:
        result = web_service.search_web("番茄", max_results=1, client=explicit)
        assert result["count"] == 1
        assert explicit_calls and not shared_calls
        assert shared.is_closed is False and explicit.is_closed is False
    finally:
        web_service.set_shared_web_client(None)
        shared.close()
        explicit.close()
