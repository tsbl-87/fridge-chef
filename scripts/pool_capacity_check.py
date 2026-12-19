r"""T-123 共享 LLM 连接池容量/并发验收（本地延迟 SSE 服务，不联网、不产生模型费用）。

用法：
    .\.venv\Scripts\python.exe scripts\pool_capacity_check.py
    .\.venv\Scripts\python.exe scripts\pool_capacity_check.py --out evaluation\results\pool-capacity.json

验证要点：
- httpx.Limits(max_connections=N) 生效：N=8 时 32 个并发请求的服务器侧峰值并发 ≤ 8；
- 所有请求成功，延迟 p50/p95 可读；
- 顺序 64 个请求复用同一条 keep-alive 连接（服务器 accept 连接数 = 1）；
- 每次新建 client（冷启动对照）时连接数随并发线性增长。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import anyio
import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.llm import LLMClient  # noqa: E402

DELAY_SECONDS = 0.05
_SSE_BODY = (
    'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\n'
    "data: [DONE]\n\n"
).encode("utf-8")


class _State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.active = 0
        self.peak_active = 0
        self.requests = 0
        self.connections = 0

    def reset(self) -> None:
        with self.lock:
            self.active = 0
            self.peak_active = 0
            self.requests = 0
            self.connections = 0


STATE = _State()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self) -> None:
        super().setup()
        with STATE.lock:
            STATE.connections += 1

    def log_message(self, *_args) -> None:  # 静音
        return

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length:
            self.rfile.read(length)
        with STATE.lock:
            STATE.active += 1
            STATE.requests += 1
            STATE.peak_active = max(STATE.peak_active, STATE.active)
        try:
            time.sleep(DELAY_SECONDS)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(_SSE_BODY)))
            self.end_headers()
            self.wfile.write(_SSE_BODY)
            self.wfile.flush()
        finally:
            with STATE.lock:
                STATE.active -= 1


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(len(ordered) * percentile) - 1))
    return round(ordered[index], 1)


async def run_scenario(
    base_url: str,
    *,
    name: str,
    concurrency: int,
    max_connections: int,
    total_requests: int | None = None,
    cold: bool = False,
) -> dict:
    total = total_requests or concurrency
    STATE.reset()
    latencies: list[float] = []
    failures = 0
    semaphore = anyio.Semaphore(concurrency)
    shared = httpx.AsyncClient(
        timeout=30,
        limits=httpx.Limits(
            max_connections=max_connections,
            max_keepalive_connections=max_connections,
        ),
    )

    async def one() -> None:
        nonlocal failures
        async with semaphore:
            client = None
            started = time.perf_counter()
            try:
                if cold:
                    client = LLMClient(
                        base_url=base_url, api_key="test-key", model="test-model", timeout=30
                    )
                    await client.complete([{"role": "user", "content": "ping"}])
                else:
                    client = LLMClient(
                        base_url=base_url,
                        api_key="test-key",
                        model="test-model",
                        http_client=shared,
                    )
                    await client.complete([{"role": "user", "content": "ping"}])
            except Exception:  # noqa: BLE001
                failures += 1
            finally:
                latencies.append((time.perf_counter() - started) * 1000)
                if cold and client is not None:
                    await client.aclose()

    started_at = time.perf_counter()
    async with anyio.create_task_group() as task_group:
        for _ in range(total):
            task_group.start_soon(one)
    elapsed = time.perf_counter() - started_at
    await shared.aclose()

    result = {
        "name": name,
        "concurrency": concurrency,
        "max_connections": max_connections,
        "total_requests": total,
        "cold_clients": cold,
        "ok": total - failures,
        "failures": failures,
        "elapsed_s": round(elapsed, 3),
        "throughput_rps": round(total / elapsed, 1) if elapsed > 0 else None,
        "latency_ms": {
            "p50": _percentile(latencies, 0.50),
            "p95": _percentile(latencies, 0.95),
            "p99": _percentile(latencies, 0.99),
            "max": round(max(latencies), 1) if latencies else None,
        },
        "server_peak_active": STATE.peak_active,
        "server_requests": STATE.requests,
        "server_connections": STATE.connections,
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out",
        default=str(ROOT / "evaluation" / "results" / "pool-capacity.json"),
    )
    args = parser.parse_args()

    server = _Server(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    scenarios: list[dict] = []
    try:
        specs = [
            dict(name="pool_limit_8__32_concurrent", concurrency=32, max_connections=8),
            dict(name="pool_limit_32__64_concurrent", concurrency=64, max_connections=32),
            dict(
                name="sequential_64__keepalive_reuse",
                concurrency=1,
                max_connections=8,
                total_requests=64,
            ),
            dict(
                name="cold_clients__32_concurrent",
                concurrency=32,
                max_connections=32,
                cold=True,
            ),
        ]
        for spec in specs:
            scenarios.append(anyio.run(lambda spec=spec: run_scenario(base_url, **spec)))
            print(json.dumps(scenarios[-1], ensure_ascii=False))
    finally:
        server.shutdown()
        server.server_close()

    checks = {
        "pool_8_respects_limit": scenarios[0]["server_peak_active"] <= 8,
        "pool_8_all_ok": scenarios[0]["failures"] == 0,
        "pool_32_respects_limit": scenarios[1]["server_peak_active"] <= 32,
        "pool_32_all_ok": scenarios[1]["failures"] == 0,
        "sequence_reuses_connection": scenarios[2]["server_connections"] <= 2,
        "sequence_all_ok": scenarios[2]["failures"] == 0,
        "cold_clients_open_many_connections": scenarios[3]["server_connections"] >= 16,
    }
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "server_delay_seconds": DELAY_SECONDS,
        "scenarios": scenarios,
        "checks": checks,
        "passed": all(checks.values()),
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("checks:", json.dumps(checks, ensure_ascii=False))
    print("passed:", report["passed"], "->", out_path)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
