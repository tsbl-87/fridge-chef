"""T-123：共享连接池上限与 SSE 流读尽后的 keep-alive 复用回归（本地延迟 SSE 服务，不联网）。"""

from __future__ import annotations

import importlib.util
import threading
from pathlib import Path

import anyio
import pytest

ROOT = Path(__file__).resolve().parent.parent
_SPEC = importlib.util.spec_from_file_location(
    "pool_capacity_check", ROOT / "scripts" / "pool_capacity_check.py"
)
assert _SPEC is not None and _SPEC.loader is not None
pool_check = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(pool_check)


@pytest.fixture(scope="module")
def sse_server():
    server = pool_check._Server(("127.0.0.1", 0), pool_check._Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_pool_limit_and_keepalive_reuse_with_done_marker(sse_server) -> None:
    result = anyio.run(
        lambda: pool_check.run_scenario(
            sse_server,
            name="pytest_pool",
            concurrency=6,
            max_connections=2,
            total_requests=12,
        )
    )
    assert result["ok"] == 12 and result["failures"] == 0
    assert result["server_requests"] == 12
    # 并发上限 2 生效，且读完 [DONE] 后的剩余流后连接被放回池里：12 请求只开 2 条连接。
    assert result["server_peak_active"] <= 2
    assert result["server_connections"] == 2
    assert result["latency_ms"]["p95"] is not None
