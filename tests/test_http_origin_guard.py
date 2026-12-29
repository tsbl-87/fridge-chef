"""HTTP 同源 Origin 防护：应对平台 CORS 回显与同站子域凭证滥用。"""

from fastapi.testclient import TestClient

from app.main import app
from app.services.request_origin import http_origin_allowed, origin_matches_host


def test_origin_matches_host_rejects_cross_site_and_sibling_subdomains() -> None:
    host = "fridgechef-health.app.workbuddy.host"
    assert origin_matches_host(f"https://{host}", host)
    assert origin_matches_host("http://127.0.0.1:8000", "127.0.0.1:8000")
    assert origin_matches_host("http://testserver", "testserver")

    assert not origin_matches_host("https://evil.v3lab.invalid", host)
    assert not origin_matches_host("https://evil.app.workbuddy.host", host)
    assert not origin_matches_host(f"https://{host}.evil.example", host)
    assert not origin_matches_host("https://fridgechef-health.app.workbuddy.host:444", host)
    assert not origin_matches_host("http://127.0.0.1:9999", "127.0.0.1:8000")
    assert not origin_matches_host("null", host)
    assert not origin_matches_host(f"https://{host}@evil.example", host)
    assert not origin_matches_host("", host)
    assert not origin_matches_host(f"https://{host}", None)


def test_http_middleware_blocks_cross_origin_with_cookie_or_bearer() -> None:
    with TestClient(app) as client:
        for method in ("get", "post", "put", "patch", "delete", "options"):
            response = getattr(client, method)(
                "/api/recipes",
                headers={
                    "Origin": "https://evil.v3lab.invalid",
                    "Sec-Fetch-Site": "cross-site",
                },
            )
            assert response.status_code == 403, (method, response.status_code, response.text)
            assert response.json()["detail"] == "跨站请求已拒绝。"
            assert response.headers["X-Request-ID"]

        sibling = client.get(
            "/api/health",
            headers={
                "Origin": "https://evil.app.workbuddy.host",
                "Sec-Fetch-Site": "same-site",
            },
        )
        assert sibling.status_code == 403
        assert sibling.json()["detail"] == "跨站请求已拒绝。"


def test_http_middleware_allows_same_origin_and_non_browser_clients() -> None:
    with TestClient(app) as client:
        same_origin = client.get(
            "/api/health",
            headers={"Origin": "http://testserver"},
        )
        assert same_origin.status_code == 200
        assert same_origin.json() == {"status": "ok"}

        no_origin = client.get("/api/health")
        assert no_origin.status_code == 200

        # 平台反代若改写内部 Host，真实浏览器同源 fetch 仍带不可伪造的
        # Sec-Fetch-Site: same-origin；不能把它误判为跨站。
        proxy_rewritten_host = client.get(
            "/api/health",
            headers={
                "Origin": "https://fridgechef-health.app.workbuddy.host",
                "Sec-Fetch-Site": "same-origin",
            },
        )
        assert proxy_rewritten_host.status_code == 200

        # 同源但没有登录：仍按正常鉴权返回 401，而不是误判为跨站。
        unauthenticated = client.get(
            "/api/recipes",
            headers={"Origin": "http://testserver"},
        )
        assert unauthenticated.status_code == 401


def test_http_origin_allowed_only_trusts_browser_same_origin_fetch_metadata() -> None:
    host = "fridgechef-health.app.workbuddy.host"
    assert http_origin_allowed(None, host)
    assert http_origin_allowed(f"https://{host}", host)
    assert http_origin_allowed(f"https://{host}", "127.0.0.1:3000", "same-origin")
    assert not http_origin_allowed("https://evil.app.workbuddy.host", host, "same-site")
    assert not http_origin_allowed("https://evil.v3lab.invalid", host, "cross-site")
    assert not http_origin_allowed("https://evil.v3lab.invalid", host, "none")
    assert not http_origin_allowed("https://evil.v3lab.invalid", host, "")
