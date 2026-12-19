#!/usr/bin/env python3
"""distributed_load_check 的压测节点脚本（stdlib only，容器内 python:3.12-alpine 运行）。

用法：python /load_worker.py --target http://host.docker.internal:8000 --duration 12 --concurrency 4 --token <jwt>
输出最后一行 JSON：requests/errors/elapsed_s/throughput_rps/latency_ms/status_counts。
"""

from __future__ import annotations

import argparse
import json
import math
import threading
import time
import urllib.error
import urllib.request


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(len(ordered) * pct + 0.999999))], 1)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True)
    parser.add_argument("--duration", type=float, default=12.0)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--token", default="")
    args = parser.parse_args()
    target = args.target.rstrip("/")

    lock = threading.Lock()
    latencies: list[float] = []
    status_counts: dict[str, int] = {}
    started = time.perf_counter()
    deadline = started + args.duration

    def worker(seed: int) -> None:
        i = seed
        local_lat: list[float] = []
        local_status: dict[str, int] = {}
        while time.perf_counter() < deadline:
            if i % 2 == 0:
                url = target + "/api/health"
                headers: dict[str, str] = {}
            else:
                url = target + "/api/recipes?query=%E7%95%AA%E8%8C%84&limit=5"
                headers = {"Authorization": "Bearer " + args.token}
            begin = time.perf_counter()
            try:
                request = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(request, timeout=20) as response:
                    status = response.status
                    response.read()
            except urllib.error.HTTPError as error:
                status = error.code
            except Exception:  # noqa: BLE001
                status = 0
            local_lat.append((time.perf_counter() - begin) * 1000)
            local_status[str(status)] = local_status.get(str(status), 0) + 1
            i += 1
        with lock:
            latencies.extend(local_lat)
            for key, value in local_status.items():
                status_counts[key] = status_counts.get(key, 0) + value

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(args.concurrency)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    elapsed = time.perf_counter() - started
    requests = sum(status_counts.values())
    errors = sum(count for status, count in status_counts.items() if not status.startswith("2"))
    print(
        json.dumps(
            {
                "requests": requests,
                "errors": errors,
                "elapsed_s": round(elapsed, 2),
                "throughput_rps": round(requests / elapsed, 1) if elapsed else None,
                "latency_ms": {
                    "p50": _percentile(latencies, 0.50),
                    "p95": _percentile(latencies, 0.95),
                    "p99": _percentile(latencies, 0.99),
                    "max": round(max(latencies), 1) if latencies else None,
                },
                "status_counts": status_counts,
                "input_has_token": bool(args.token),
            },
            ensure_ascii=False,
        )
    )
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
