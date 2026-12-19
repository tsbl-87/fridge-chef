"""T-128 长时混合负载压测（本机进程内 ASGI + SQLite，无外网、不产生模型费用）。

用法：
    .\.venv\Scripts\python.exe scripts\soak_load.py --duration 120 --concurrency 8

按 4 种请求混合循环：/api/health、/api/recipes?query=番茄、/api/chat/suggestions、
/api/fitness/progress；输出总请求/错误/吞吐/延迟 p50,p95,p99 与按接口统计到
evaluation/results/soak-load.json。只压已实现的读路径 + ASGI 全中间件栈。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 在导入 app.config 之前设置测试环境（不覆盖已有真实值）。
os.environ.setdefault("JWT_SECRET", "load-test-only-jwt-secret-0123456789abcdef0123456789")
os.environ.setdefault("RATE_LIMIT_ENABLED", "0")
os.environ.setdefault("AUTH_COOKIE_ENABLED", "0")

import httpx  # noqa: E402
from sqlmodel import Session  # noqa: E402

from app.database import get_session, make_engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services.metrics import metrics  # noqa: E402
from data.seed import seed_recipes  # noqa: E402

# 压测时每个请求都打访问日志太吵；只保留 warning 以上（指标仍然统计）。
import logging  # noqa: E402

logging.getLogger("fridgechef.access").setLevel(logging.WARNING)


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(len(ordered) * percentile) - 1))
    return round(ordered[index], 1)


def _summarize(latencies: list[float]) -> dict:
    return {
        "count": len(latencies),
        "p50": _percentile(latencies, 0.50),
        "p95": _percentile(latencies, 0.95),
        "p99": _percentile(latencies, 0.99),
        "max": round(max(latencies), 1) if latencies else None,
    }


async def _run(duration: float, concurrency: int) -> dict:
    # 用临时文件 SQLite（WAL + 多连接），不能像单测那样用 StaticPool 单连接——并发会串 session。
    workdir = Path(tempfile.mkdtemp(prefix="fridgechef-soak-"))
    engine = make_engine(f"sqlite:///{(workdir / 'soak.db').as_posix()}")
    engine.dispose()
    # 建表：make_engine 不建表，借用 init_db 的模型元数据（用同一文件库）。
    from app.database import init_db

    init_db(engine)
    with Session(engine) as session:
        seed_recipes(session)

    def override_get_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    metrics.reset()
    stats: dict[str, dict] = {}
    total_requests = 0
    errors = 0

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://soak.local", timeout=30
    ) as client:
        registered = await client.post(
            "/api/auth/register",
            json={"username": "soak_user_" + str(int(time.time())), "password": "secret123"},
        )
        registered.raise_for_status()
        headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
        await client.post("/api/pantry/items", headers=headers, json={"name": "鸡蛋"})

        requests_specs = [
            ("health", "GET", "/api/health", None, None),
            ("recipes_query", "GET", "/api/recipes", {"query": "番茄", "limit": 5}, headers),
            ("suggestions", "GET", "/api/chat/suggestions", None, headers),
            ("progress", "GET", "/api/fitness/progress", None, headers),
        ]

        def record(name: str, status: int, duration_ms: float) -> None:
            nonlocal total_requests, errors
            total_requests += 1
            bucket = stats.setdefault(name, {"count": 0, "errors": 0, "latencies": []})
            bucket["count"] += 1
            bucket["latencies"].append(duration_ms)
            if not 200 <= status < 400:
                bucket["errors"] += 1
                errors += 1

        stop_at = time.perf_counter() + duration

        async def worker(worker_id: int) -> None:
            i = worker_id
            while time.perf_counter() < stop_at:
                name, method, path, params, hdrs = requests_specs[i % len(requests_specs)]
                i += 1
                started = time.perf_counter()
                try:
                    response = await client.request(method, path, params=params, headers=hdrs)
                    status = response.status_code
                except Exception:  # noqa: BLE001
                    status = 0
                record(name, status, (time.perf_counter() - started) * 1000)

        started_at = time.perf_counter()
        await asyncio.gather(*(worker(i) for i in range(concurrency)))
        elapsed = time.perf_counter() - started_at

    app.dependency_overrides.clear()
    engine.dispose()
    shutil.rmtree(workdir, ignore_errors=True)
    snapshot = metrics.snapshot()
    per_endpoint = {
        name: {
            "count": bucket["count"],
            "errors": bucket["errors"],
            "latency_ms": _summarize(bucket["latencies"]),
        }
        for name, bucket in sorted(stats.items())
    }
    all_latencies = [lat for bucket in stats.values() for lat in bucket["latencies"]]
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "duration_s": round(elapsed, 2),
        "concurrency": concurrency,
        "total_requests": total_requests,
        "ok_requests": total_requests - errors,
        "error_requests": errors,
        "throughput_rps": round(total_requests / elapsed, 1) if elapsed else None,
        "latency_ms": _summarize(all_latencies),
        "by_endpoint": per_endpoint,
        "metrics_snapshot": {
            "requests_total": snapshot["requests"]["total"],
            "by_status": snapshot["requests"]["by_status"],
            "rate_limited": snapshot["requests"]["rate_limited"],
            "server_errors": snapshot["requests"]["server_errors"],
            "latency_ms": snapshot["requests"]["latency_ms"],
        },
        "passed": errors == 0 and total_requests > 0,
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration", type=float, default=120.0)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument(
        "--out", default=str(ROOT / "evaluation" / "results" / "soak-load.json")
    )
    args = parser.parse_args()
    result = asyncio.run(_run(args.duration, args.concurrency))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
