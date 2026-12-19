r"""T-128 真实外网并发验收：用 .env 的真实 DeepSeek Key 同时发 N 个最小补全请求。

会产生少量 token 费用。用法：
    .\.venv\Scripts\python.exe scripts\live_concurrency_check.py --concurrency 4 --requests 8

输出 evaluation/results/live-concurrency.json（不含 Key / 不打印 Key）：
成功数、失败数、耗时、吞吐、延迟 p50/p95/max、token 合计与平均。
走的是与聊天相同的共享 httpx 连接池 / LLMClient。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 仅本脚本进程使用的 JWT（不需要真密钥；不覆盖环境里已有值）。
os.environ.setdefault("JWT_SECRET", "live-concurrency-check-jwt-secret-0123456789abcdef")

import anyio  # noqa: E402
import httpx  # noqa: E402

from app.config import settings  # noqa: E402
from app.services.llm import LLMClient  # noqa: E402

PLACEHOLDER_KEYS = {"", "sk-xxxx", "change-me", "anonymous-public"}


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(len(ordered) * percentile + 0.999999)))
    return round(ordered[index], 1)


async def _run(concurrency: int, total: int) -> dict:
    if not settings.llm_api_key or settings.llm_api_key.strip() in PLACEHOLDER_KEYS:
        return {"configured": False, "passed": False, "message": "未配置 LLM_API_KEY"}

    shared = httpx.AsyncClient(
        timeout=httpx.Timeout(60.0, connect=10.0),
        limits=httpx.Limits(max_connections=max(2, concurrency), max_keepalive_connections=concurrency),
    )
    semaphore = anyio.Semaphore(concurrency)
    latencies: list[float] = []
    failures: list[str] = []
    prompt_tokens = 0
    completion_tokens = 0
    models: set[str] = set()

    async def one(index: int) -> None:
        nonlocal prompt_tokens, completion_tokens
        async with semaphore:
            client = LLMClient(
                base_url=settings.llm_base_url,
                api_key=settings.llm_api_key,
                model=settings.llm_model,
                timeout=45,
                http_client=shared,
            )
            started = time.perf_counter()
            try:
                text = await client.complete(
                    [
                        {"role": "system", "content": "你是测试助手，只回答一个字。"},
                        {"role": "user", "content": f"第{index}个请求：请只回复「好」。"},
                    ],
                    temperature=0,
                    max_tokens=256,
                )
                if not text.strip():
                    failures.append(f"empty_response:{index}")
                usage = client.last_usage or {}
                prompt_tokens += int(usage.get("prompt_tokens") or 0)
                completion_tokens += int(usage.get("completion_tokens") or 0)
                models.add(client.model)
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{type(exc).__name__}:{index}")
            finally:
                latencies.append((time.perf_counter() - started) * 1000)

    started = time.perf_counter()
    async with anyio.create_task_group() as task_group:
        for i in range(total):
            task_group.start_soon(one, i)
    elapsed = time.perf_counter() - started
    await shared.aclose()

    return {
        "configured": True,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider_base_url": settings.llm_base_url,
        "model": settings.llm_model,
        "concurrency": concurrency,
        "total_requests": total,
        "ok": total - len(failures),
        "failures": failures,
        "elapsed_s": round(elapsed, 3),
        "throughput_rps": round(total / elapsed, 2) if elapsed else None,
        "latency_ms": {
            "p50": _percentile(latencies, 0.50),
            "p95": _percentile(latencies, 0.95),
            "max": round(max(latencies), 1) if latencies else None,
        },
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "models": sorted(models),
        "passed": not failures,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--requests", type=int, default=8)
    parser.add_argument(
        "--out", default=str(ROOT / "evaluation" / "results" / "live-concurrency.json")
    )
    args = parser.parse_args()
    result = anyio.run(_run, args.concurrency, args.requests)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    if not result.get("configured"):
        return 2
    return 0 if result.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
