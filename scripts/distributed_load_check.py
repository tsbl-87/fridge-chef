r"""T-140 容器化多节点分布式压测（同一宿主机上的多个独立网络命名空间；不是物理多机）。

前置：FridgeChef 在 127.0.0.1:8000 运行（宿主机，容器通过 host.docker.internal:8000 访问）。
启动 N 个独立 python:3.12-alpine 容器（各自 --rm），每个容器内 --concurrency 个线程发
/api/health 与 /api/recipes?query=番茄&limit=5；汇总节点结果到
evaluation/results/distributed-load-check.json。

用法：.\.venv\Scripts\python.exe scripts\distributed_load_check.py --nodes 4 --concurrency 4 --duration 12

诚实边界：所有容器都在同一台机器上，只是网络隔离的多个「节点」；不能替代真正多机（不同物理/云主机、真实广域网络）。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON_IMAGE = os.environ.get(
    "FRIDGECHEF_LOAD_PYTHON_IMAGE", "docker.m.daocloud.io/library/python:3.12-alpine"
)
WORKER = ROOT / "scripts" / "load_worker.py"


def _post_json(url: str, body: object, timeout: float = 15) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except Exception as error:  # noqa: BLE001
        return 0, {"error": str(error)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--nodes", type=int, default=4)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--duration", type=float, default=12.0)
    parser.add_argument("--app", default="http://127.0.0.1:8000")
    parser.add_argument("--target", default="http://host.docker.internal:8000")
    parser.add_argument(
        "--out", default=str(ROOT / "evaluation" / "results" / "distributed-load-check.json")
    )
    args = parser.parse_args()

    username = "distload_" + uuid.uuid4().hex[:10]
    status, registered = _post_json(
        args.app + "/api/auth/register",
        {"username": username, "password": "secret123"},
    )
    if status != 201 or "access_token" not in registered:
        print("注册压测用户失败：", status, str(registered)[:200])
        return 2
    token = registered["access_token"]

    run_id = uuid.uuid4().hex[:6]
    commands = []
    for index in range(args.nodes):
        name = f"fc-load-{run_id}-{index}"
        commands.append(
            [
                "docker", "run", "--rm", "--name", name,
                "-v", f"{WORKER}:/load_worker.py:ro",
                PYTHON_IMAGE, "python", "/load_worker.py",
                "--target", args.target,
                "--duration", str(args.duration),
                "--concurrency", str(args.concurrency),
                "--token", token,
            ]
        )

    def run_node(index: int) -> dict:
        try:
            completed = subprocess.run(
                commands[index], capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=180,
            )
        except Exception as error:  # noqa: BLE001
            return {"node": index, "ok": False, "error": str(error)}
        lines = [line for line in completed.stdout.splitlines() if line.strip()]
        parsed = None
        if lines:
            try:
                parsed = json.loads(lines[-1])
            except ValueError:
                parsed = None
        return {
            "node": index,
            "ok": completed.returncode == 0 and parsed is not None,
            "returncode": completed.returncode,
            "result": parsed,
            "stderr_tail": completed.stderr[-300:],
        }

    started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.nodes) as pool:
        nodes = list(pool.map(run_node, range(args.nodes)))
    wall_elapsed = round(time.perf_counter() - started, 2)

    ok_nodes = [n for n in nodes if n.get("ok")]
    total_requests = sum((n["result"] or {}).get("requests", 0) for n in ok_nodes)
    total_errors = sum((n["result"] or {}).get("errors", 0) for n in ok_nodes)
    node_elapsed = max(((n["result"] or {}).get("elapsed_s", 0) for n in ok_nodes), default=0)
    all_status: dict[str, int] = {}
    for node in ok_nodes:
        for status_key, count in ((node["result"] or {}).get("status_counts") or {}).items():
            all_status[status_key] = all_status.get(status_key, 0) + count

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": "multi-container on ONE host (network-isolated load nodes); NOT physical multi-host",
        "notes": "容器共享宿主内核/网卡，仅网络命名空间隔离；真正多机需要第二台物理机/云主机。",
        "nodes_requested": args.nodes,
        "concurrency_per_node": args.concurrency,
        "duration_s": args.duration,
        "target_from_nodes": args.target,
        "app_from_host": args.app,
        "wall_elapsed_s": wall_elapsed,
        "nodes_ok": len(ok_nodes),
        "total_requests": total_requests,
        "total_errors": total_errors,
        "throughput_rps": round(total_requests / node_elapsed, 1) if node_elapsed else None,
        "node_elapsed_s": node_elapsed,
        "status_counts": all_status,
        "nodes": nodes,
        "checks": {
            "all_nodes_ok": len(ok_nodes) == args.nodes,
            "no_errors": total_errors == 0 and total_requests > 0,
            "multiple_nodes": len(ok_nodes) >= 2,
        },
    }
    report["passed"] = all(report["checks"].values())
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
