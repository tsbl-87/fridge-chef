"""T-142：SSRF DNS rebinding 防护 —— 校验后的公网 IP 被钉到连接层，不再二次解析域名。"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpcore
import httpx

from app.services import web as web_service


def test_pinned_backend_connects_to_pinned_ip_only_inside_context(monkeypatch) -> None:
    seen: list[tuple[str, int]] = []

    def fake_connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        seen.append((host, port))
        return "stream"

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", fake_connect_tcp)
    backend = web_service._PinnedNetworkBackend()
    with web_service._pinned_ip("example.com", "93.184.216.34"):
        assert backend.connect_tcp("example.com", 443) == "stream"
    assert seen[-1] == ("93.184.216.34", 443)
    # 退出上下文后不再钉：回落正常解析（例如 search_web 的固定 Bing 主机）。
    backend.connect_tcp("example.com", 80)
    assert seen[-1] == ("example.com", 80)
    assert web_service._current_pin("example.com") is None


def test_create_shared_web_client_installs_pinned_backend() -> None:
    client = web_service.create_shared_web_client()
    try:
        transport = client._transport
        assert isinstance(transport, httpx.HTTPTransport)
        assert isinstance(
            transport._pool._network_backend, web_service._PinnedNetworkBackend
        )
    finally:
        client.close()


def test_fetch_webpage_connects_to_validated_ip_not_host_dns(monkeypatch) -> None:
    """URL 主机是 example.com，但连接层只连 _validate_url_with_pin 给的 127.0.0.1。"""
    seen_hosts: list[str | None] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            seen_hosts.append(self.headers.get("Host"))
            body = (
                b"<html><head><title>pinned test</title></head>"
                b"<body><p>pinned ok</p></body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def fake_validate(url: str) -> tuple[str, str, str]:
        # 模拟校验阶段把 example.com 解析成公网 IP；连接阶段必须用这里的 pin，而不是重新解析。
        return url, "example.com", "127.0.0.1"

    monkeypatch.setattr(web_service, "_validate_url_with_pin", fake_validate)
    client = web_service.create_shared_web_client()
    try:
        result = web_service.fetch_webpage(
            f"http://example.com:{port}/recipe", client=client, max_chars=200
        )
        assert result["title"] == "pinned test"
        assert "pinned ok" in result["content"]
        assert seen_hosts and seen_hosts[0] == f"example.com:{port}"
    finally:
        client.close()
        server.shutdown()
        server.server_close()
