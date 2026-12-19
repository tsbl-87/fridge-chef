r"""T-130 多 worker（单机）+ 多客户端并发验收脚本。

启动一个真实 uvicorn（3 个 worker 进程、同一端口、临时 SQLite 文件库），然后验证：
1. 多个 worker 的 Prometheus 指标用 worker_id 标签区分（同端口抓取不会串 series）；
2. 数据库后端限流跨 worker 共享（login 限额 5/min：15 次请求恰好 5×401 + 10×429）；
3. 16 个客户端线程并发打 /api/health + /api/recipes 若干秒：统计吞吐、延迟、错误。

用法：.\.venv\Scripts\python.exe scripts\multiworker_check.py
输出：evaluation/results/multiworker-check.json
注意：这是**单机**多 worker/多客户端验收，不是多机压测。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

WORKER_RE = re.compile(r'worker_id="([^"]+)"')


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: object | None = None,
    timeout: float = 15,
) -> tuple[int, bytes, dict[str, str]]:
    data = None
    request_headers = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read(), dict(error.headers)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(len(ordered) * pct + 0.999999))
    return round(ordered[index], 1)


def _wait_ready(base: str, proc: subprocess.Popen, timeout: float = 60.0) -> None:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"uvicorn 提前退出，退出码 {proc.returncode}")
        try:
            status, _, _ = _request(base + "/api/health", timeout=2)
            if status == 200:
                return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.5)
    raise RuntimeError("等待 uvicorn 就绪超时")


def _kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        proc.terminate()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--clients", type=int, default=16)
    parser.add_argument("--seconds", type=float, default=15.0)
    parser.add_argument(
        "--out", default=str(ROOT / "evaluation" / "results" / "multiworker-check.json")
    )
    parser.add_argument("--keep-server", action="store_true")
    args = parser.parse_args()

    workdir = Path(tempfile.mkdtemp(prefix="fridgechef-mw-"))
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    scrape_token = "multiworker-scrape-token"
    db_url = "sqlite:///" + (workdir / "multiworker.db").as_posix()

    env = dict(os.environ)
    env.update(
        {
            "PYTHONPATH": str(ROOT),
            "PYTHONIOENCODING": "utf-8",
            "DATABASE_URL": db_url,
            "RATE_LIMIT_ENABLED": "1",
            "RATE_LIMIT_BACKEND": "database",
            "LOGIN_RATE_LIMIT_PER_MINUTE": "5",
            "AUTH_COOKIE_ENABLED": "0",
            "TOKEN_CLEANUP_INTERVAL_SECONDS": "0",
            "METRICS_SCRAPE_TOKEN": scrape_token,
            "LOG_JSON": "0",
        }
    )
    env.setdefault("JWT_SECRET", "multiworker-only-jwt-secret-0123456789abcdef0123456789")

    log_path = workdir / "uvicorn.log"
    log_file = open(log_path, "wb")
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--workers",
        str(args.workers),
        "--log-level",
        "warning",
    ]
    proc = subprocess.Popen(
        command, cwd=str(ROOT), env=env, stdout=log_file, stderr=subprocess.STDOUT
    )
    try:
        _wait_ready(base, proc)
        scrape_headers = {"Authorization": "Bearer " + scrape_token}
        worker_ids: set[str] = set()
        for _ in range(40):
            status, raw, _ = _request(
                base + "/api/metrics/prometheus", headers=scrape_headers
            )
            if status == 200:
                worker_ids.update(WORKER_RE.findall(raw.decode("utf-8")))
        worker_labels = sorted(worker_ids)

        # 跨 worker 共享限流验证：注册后连续 15 次错密码登录（限额 5/min）。
        username = "mw_user_" + str(int(time.time()))
        status, raw, _ = _request(
            base + "/api/auth/register",
            method="POST",
            body={"username": username, "password": "secret123"},
        )
        assert status == 201, (status, raw[:200])
        login_statuses: list[int] = []
        for _ in range(15):
            status, _, _ = _request(
                base + "/api/auth/login",
                method="POST",
                body={"username": username, "password": "wrong-pass"},
            )
            login_statuses.append(status)
        token = json.loads(raw)["access_token"]
        headers = {"Authorization": "Bearer " + token}

        latencies: list[float] = []
        status_counts: dict[str, int] = {}
        lock = threading.Lock()
        deadline = time.perf_counter() + args.seconds

        def client_worker(worker_index: int) -> None:
            counter = worker_index
            while time.perf_counter() < deadline:
                path = "/api/health" if counter % 2 == 0 else "/api/recipes?query=%E7%95%AA%E8%8C%84&limit=5"
                request_headers = {} if counter % 2 == 0 else headers
                started = time.perf_counter()
                try:
                    status, _, _ = _request(base + path, headers=request_headers, timeout=30)
                except Exception:  # noqa: BLE001
                    status = 0
                elapsed_ms = (time.perf_counter() - started) * 1000
                with lock:
                    latencies.append(elapsed_ms)
                    status_counts[str(status)] = status_counts.get(str(status), 0) + 1
                counter += 2

        started = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.clients) as pool:
            list(pool.map(client_worker, range(args.clients)))
        load_elapsed = time.perf_counter() - started

        total = len(latencies)
        error_count = sum(count for status, count in status_counts.items() if status == "0" or not status.startswith("2"))
        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "scope": "single-host multi-worker + multi-thread clients (NOT multi-machine)",
            "workers": args.workers,
            "clients": args.clients,
            "duration_s": round(load_elapsed, 2),
            "distinct_worker_ids": worker_labels,
            "worker_label_count": len(worker_labels),
            "rate_limit_across_workers": {
                "login_limit_per_minute": 5,
                "statuses": login_statuses,
                "non_429": sum(1 for s in login_statuses if s != 429),
                "count_429": sum(1 for s in login_statuses if s == 429),
                "shared_correctly": login_statuses.count(401) == 5
                and login_statuses.count(429) == 10,
            },
            "load": {
                "requests": total,
                "errors": error_count,
                "throughput_rps": round(total / load_elapsed, 1) if load_elapsed else None,
                "latency_ms": {
                    "p50": _percentile(latencies, 0.50),
                    "p95": _percentile(latencies, 0.95),
                    "p99": _percentile(latencies, 0.99),
                    "max": round(max(latencies), 1) if latencies else None,
                },
                "status_counts": status_counts,
            },
            "checks": {
                "multiple_worker_ids_exposed": len(worker_labels) >= 2,
                "worker_id_labels_present": len(worker_labels) >= 1,
                "rate_limit_shared_across_workers": login_statuses.count(401) == 5
                and login_statuses.count(429) == 10,
                "load_no_errors": error_count == 0 and total > 0,
            },
        }
        report["passed"] = all(report["checks"].values())
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))
        if args.keep_server:
            print("KEEP", base, proc.pid)
            return 0
        return 0 if report["passed"] else 1
    finally:
        log_file.close()
        if not args.keep_server:
            _kill_tree(proc)
        else:
            # 保留服务器时也把输出告知调用者（不在这里杀进程）。
            pass


if __name__ == "__main__":
    raise SystemExit(main())
