"""本地单机 SLO 基线：读接口混合并发 + 周计划冷/热请求，输出可复核 JSON。

用法：
    python scripts/slo_gate.py --seconds 20 --concurrency 16

边界：这是同一台宿主机、单进程 uvicorn 之外的 in-process ASGI + SQLite 文件库压测；
是受控基线，不是生产容量承诺。周计划冷启动在高负载下仍会显著变慢；Redis 共享
缓存的跨进程命中由 tests/test_plan_cache_redis.py 与 docs/32 的独立证据覆盖。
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
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("JWT_SECRET", "slo-gate-only-secret-0123456789abcdef0123456789")
os.environ.setdefault("RATE_LIMIT_ENABLED", "0")
os.environ.setdefault("AUTH_COOKIE_ENABLED", "0")
os.environ.setdefault("HOME_SUGGESTIONS_AI_ENABLED", "0")

import httpx  # noqa: E402
from sqlmodel import Session  # noqa: E402

from app.database import get_session, init_db, make_engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services import fitness_plan  # noqa: E402
from app.services.food_nutrition import seed_food_nutrition  # noqa: E402
from data.seed import seed_recipes  # noqa: E402

# SLO 是“受控本机基线”的验收目标，不是生产 SLA。
TARGETS = {
    "error_rate_max": 0.005,
    "read_api_p95_ms_max": 500.0,
    "weekly_warm_p95_ms_max": 500.0,
    "weekly_cold_ms_max": 5000.0,
}
PROFILES = [
    {
        "sex": "male", "age": 30, "height_cm": 175, "weight_kg": 70, "activity_level": "moderate",
        "goal": "maintain", "fitness_goals": [], "profile_direction": "medical", "chronic_tags": ["hypertension"],
    },
    {
        "sex": "female", "age": 25, "height_cm": 165, "weight_kg": 60, "activity_level": "active",
        "goal": "lose_fat", "fitness_goals": ["lose_fat"], "profile_direction": "fitness",
    },
    {
        "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70, "activity_level": "moderate",
        "goal": "gain_muscle", "fitness_goals": ["gain_muscle"], "profile_direction": "fitness",
    },
]


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(len(ordered) * pct) - 1))
    return round(ordered[idx], 1)


def _summary(values: list[float]) -> dict:
    return {
        "count": len(values),
        "p50_ms": _percentile(values, 0.50),
        "p95_ms": _percentile(values, 0.95),
        "p99_ms": _percentile(values, 0.99),
        "max_ms": round(max(values), 1) if values else None,
    }


async def run(seconds: float, concurrency: int) -> dict:
    workdir = Path(tempfile.mkdtemp(prefix="fridgechef-slo-"))
    engine = make_engine(f"sqlite:///{(workdir / 'slo.db').as_posix()}")
    engine.dispose()
    init_db(engine)
    with Session(engine) as session:
        seed_recipes(session)
        seed_food_nutrition(session)

    def override_get_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    fitness_plan.clear_meal_plan_cache()
    users: list[dict[str, object]] = []
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver", timeout=120) as client:
            for index, profile in enumerate(PROFILES):
                reg = await client.post(
                    "/api/auth/register",
                    json={"username": f"slo_u_{index}_{int(time.time())}", "password": "secret123"},
                )
                reg.raise_for_status()
                headers = {"Authorization": "Bearer " + reg.json()["access_token"]}
                saved = await client.put(
                    "/api/profile", headers=headers,
                    json={k: v for k, v in profile.items() if k != "chronic_tags"},
                )
                saved.raise_for_status()
                # 慢病标签通过聊天外的 profile API 字段可写入；若接口不接受则使用测试用户对象前已跳过。
                if profile.get("chronic_tags"):
                    from app.models import User
                    with Session(engine) as session:
                        uid = int(reg.json()["user"]["id"])
                        user = session.get(User, uid)
                        if user is not None:
                            user.chronic_tags = list(profile["chronic_tags"])
                            session.add(user)
                            session.commit()
                users.append({"headers": headers, "profile": profile})

            # 每个画像一次冷启动；再次请求同一画像为热缓存。
            cold_ms: list[float] = []
            warm_ms: list[float] = []
            for item in users:
                headers = item["headers"]
                started = time.perf_counter()
                first = await client.get("/api/fitness/meal-plan", headers=headers, params={"scope": "week"})
                elapsed = (time.perf_counter() - started) * 1000
                first.raise_for_status()
                cold_ms.append(round(elapsed, 1))
                started = time.perf_counter()
                again = await client.get("/api/fitness/meal-plan", headers=headers, params={"scope": "week"})
                elapsed = (time.perf_counter() - started) * 1000
                again.raise_for_status()
                warm_ms.append(round(elapsed, 1))

            main_headers = users[1]["headers"]
            weekly_warm: list[float] = []
            stats: dict[str, dict[str, object]] = {}
            errors = 0
            total = 0
            stop_at = time.perf_counter() + seconds
            endpoints = [
                ("health", "/api/health", None),
                ("recipes_query", "/api/recipes", {"query": "番茄", "limit": 5}),
                ("suggestions", "/api/chat/suggestions", None),
                ("progress", "/api/fitness/progress", None),
                ("weekly_plan", "/api/fitness/meal-plan", {"scope": "week"}),
            ]

            def record(name: str, status: int, elapsed_ms: float) -> None:
                nonlocal errors, total
                total += 1
                bucket = stats.setdefault(name, {"count": 0, "errors": 0, "latencies": []})
                bucket["count"] += 1
                bucket["latencies"].append(elapsed_ms)
                if not 200 <= status < 400:
                    bucket["errors"] += 1
                    errors += 1

            async def worker(offset: int) -> None:
                index = offset
                while time.perf_counter() < stop_at:
                    name, path, params = endpoints[index % len(endpoints)]
                    index += 1
                    headers = main_headers
                    started = time.perf_counter()
                    status = 0
                    try:
                        response = await client.get(path, headers=headers, params=params)
                        status = response.status_code
                    except Exception:  # noqa: BLE001
                        status = 0
                    elapsed_ms = (time.perf_counter() - started) * 1000
                    record(name, status, elapsed_ms)
                    if name == "weekly_plan":
                        weekly_warm.append(elapsed_ms)

            started_at = time.perf_counter()
            await asyncio.gather(*(worker(i) for i in range(concurrency)))
            elapsed_seconds = time.perf_counter() - started_at
    finally:
        app.dependency_overrides.clear()
        fitness_plan.clear_meal_plan_cache()
        engine.dispose()
        shutil.rmtree(workdir, ignore_errors=True)

    per_endpoint = {
        name: {
            "count": bucket["count"],
            "errors": bucket["errors"],
            "latency": _summary(bucket["latencies"]),
        }
        for name, bucket in sorted(stats.items())
    }
    read_latencies = [
        latency
        for name, bucket in stats.items()
        if name != "weekly_plan"
        for latency in bucket["latencies"]
    ]
    all_latencies = [latency for bucket in stats.values() for latency in bucket["latencies"]]
    error_rate = (errors / total) if total else 1.0
    checks = {
        "error_rate": {
            "actual": round(error_rate, 6), "target": TARGETS["error_rate_max"], "pass": error_rate <= TARGETS["error_rate_max"],
        },
        "read_api_p95_ms": {
            "actual": _percentile(read_latencies, 0.95),
            "target": TARGETS["read_api_p95_ms_max"],
            "pass": (_percentile(read_latencies, 0.95) or 0) <= TARGETS["read_api_p95_ms_max"],
        },
        "weekly_warm_p95_ms": {
            "actual": _percentile(weekly_warm, 0.95),
            "target": TARGETS["weekly_warm_p95_ms_max"],
            "pass": (_percentile(weekly_warm, 0.95) or 0) <= TARGETS["weekly_warm_p95_ms_max"],
        },
        "weekly_cold_ms": {
            "actual": cold_ms,
            "target": TARGETS["weekly_cold_ms_max"],
            "pass": max(cold_ms) <= TARGETS["weekly_cold_ms_max"],
        },
    }
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "environment": {
            "kind": "in-process ASGI + temp SQLite WAL, single process, no external LLM calls",
            "python": sys.version.split()[0],
            "concurrency": concurrency,
            "duration_seconds": round(elapsed_seconds, 2),
            "slo_scope": "controlled local baseline, not a production SLA",
            "targets": TARGETS,
        },
        "total_requests": total,
        "errors": errors,
        "error_rate": round(error_rate, 6),
        "throughput_rps": round(total / elapsed_seconds, 1) if elapsed_seconds else 0.0,
        "latency_ms": _summary(all_latencies),
        "per_endpoint": per_endpoint,
        "weekly_plan": {
            "cold_ms": cold_ms,
            "warm_ms": warm_ms,
            "warm_p95_ms": _percentile(weekly_warm, 0.95),
        },
        "checks": checks,
        "passed": all(check["pass"] for check in checks.values()),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=20.0)
    parser.add_argument("--concurrency", type=int, default=16)
    parser.add_argument("--out", default=str(ROOT / "evaluation" / "results" / "slo-gate.json"))
    args = parser.parse_args()
    result = asyncio.run(run(args.seconds, args.concurrency))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
