r"""T-139 Redis Cluster 副本故障转移 + 槽位重分片验收（本地 6 节点集群）。

前置：docker run 起 ops/redis-cluster/start-ha.sh（3 master + 3 replica，端口 7001~7006）。
用法：.\.venv\Scripts\python.exe scripts\redis_cluster_ha_check.py
输出：evaluation/results/redis-cluster-ha.json

步骤：读 CLUSTER NODES 拓扑 → 对一个 master 的 replica 发 CLUSTER FAILOVER 并等主从角色互换 →
对新 master 做限流计数 → redis-cli --cluster reshard 1000 slots → 验证槽位仍 16384 且限流可用。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import redis  # noqa: E402

from app.services.rate_limit import RedisFixedWindowLimiter  # noqa: E402

URL = os.environ.get("FRIDGECHEF_TEST_REDIS_CLUSTER_URL", "redis://127.0.0.1:7001/0")
CONTAINER = os.environ.get("FRIDGECHEF_REDIS_CLUSTER_CONTAINER", "fridgechef-redis-cluster")
HOST = "127.0.0.1"


def _parse_nodes(text: str) -> list[dict]:
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 8:
            continue
        node_id, addr, flags, master_id = parts[0], parts[1], parts[2], parts[3]
        slots = []
        for token in parts[8:]:
            if token.startswith("["):
                continue
            if "-" in token:
                start, end = token.split("-", 1)
                slots.append((int(start), int(end)))
            elif token.isdigit():
                slots.append((int(token), int(token)))
        rows.append(
            {
                "id": node_id,
                "addr": addr,
                "port": int(addr.rsplit(":", 1)[1].split("@")[0]),
                "flags": flags,
                "master_id": master_id if master_id != "-" else None,
                "is_master": "master" in flags.split(","),
                "slots": slots,
                "slot_count": sum(b - a + 1 for a, b in slots),
            }
        )
    return rows


def _nodes_from(port: int) -> list[dict]:
    client = redis.Redis(host=HOST, port=port, socket_timeout=10, socket_connect_timeout=5)
    try:
        text = client.execute_command("CLUSTER", "NODES")
        if isinstance(text, bytes):
            text = text.decode("utf-8", "replace")
        return _parse_nodes(text)
    finally:
        client.close()


def _topology_summary(rows: list[dict]) -> dict:
    masters = [r for r in rows if r["is_master"]]
    replicas = [r for r in rows if not r["is_master"]]
    return {
        "masters": [r["port"] for r in masters],
        "replicas": [r["port"] for r in replicas],
        "master_count": len(masters),
        "replica_count": len(replicas),
        "total_slots": sum(r["slot_count"] for r in masters),
        "masters_with_replica": sum(
            1 for m in masters if any(rep["master_id"] == m["id"] for rep in replicas)
        ),
    }


def _new_cluster_client() -> redis.cluster.RedisCluster:
    from redis.cluster import RedisCluster

    return RedisCluster.from_url(
        URL,
        require_full_coverage=False,
        socket_timeout=10,
        socket_connect_timeout=5,
    )


def _limiter_works_after(prefix: str) -> bool:
    rc = _new_cluster_client()
    try:
        limiter = RedisFixedWindowLimiter(rc, clock=lambda: 1_700_000_000.0)
        first = [limiter.hit(f"{prefix}:{i}", limit=1, window_seconds=60)[0] for i in range(20)]
        second = [limiter.hit(f"{prefix}:{i}", limit=1, window_seconds=60)[0] for i in range(20)]
        return first == [True] * 20 and second == [False] * 20
    finally:
        try:
            rc.close()
        except Exception:  # noqa: BLE001
            pass


def main() -> int:
    rows = _nodes_from(7001)
    before = _topology_summary(rows)
    if before["master_count"] != 3 or before["replica_count"] != 3:
        print("需要 3 master + 3 replica 集群，当前：", before)
        return 2

    # 1) 选一个 master 及其 replica 做优雅 failover。
    master = next(r for r in rows if r["is_master"] and r["slot_count"] > 0)
    replica = next(r for r in rows if not r["is_master"] and r["master_id"] == master["id"])
    failover_started = time.perf_counter()
    replica_client = redis.Redis(
        host=HOST, port=replica["port"], socket_timeout=10, socket_connect_timeout=5
    )
    try:
        replica_client.execute_command("CLUSTER", "FAILOVER")
    finally:
        replica_client.close()

    observer_port = next(r["port"] for r in rows if r["port"] != master["port"])
    became_swapped = False
    deadline = time.perf_counter() + 30
    last_rows = rows
    while time.perf_counter() < deadline:
        time.sleep(0.5)
        try:
            last_rows = _nodes_from(observer_port)
        except Exception:  # noqa: BLE001
            continue
        old = next((r for r in last_rows if r["id"] == master["id"]), None)
        new = next((r for r in last_rows if r["id"] == replica["id"]), None)
        if old and new and not old["is_master"] and new["is_master"]:
            became_swapped = True
            break
    failover_elapsed = round(time.perf_counter() - failover_started, 2)
    after_failover = _topology_summary(last_rows)
    limiter_after_failover = _limiter_works_after("cluster:ha:failover")

    # 2) reshard：从当前一个 master 移 1000 slot 给另一个 master。
    masters = [r for r in last_rows if r["is_master"] and r["slot_count"] > 0]
    source, target = masters[0], masters[1]
    source_slots_before = source["slot_count"]
    target_slots_before = target["slot_count"]
    reshard = subprocess.run(
        [
            "docker", "exec", CONTAINER, "redis-cli", "--cluster", "reshard",
            f"{HOST}:7001", "--cluster-from", source["id"], "--cluster-to", target["id"],
            "--cluster-slots", "1000", "--cluster-yes",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    time.sleep(1.5)
    after_reshard_rows = _nodes_from(7001)
    after_reshard = _topology_summary(after_reshard_rows)
    source_after = next((r for r in after_reshard_rows if r["id"] == source["id"]), None)
    target_after = next((r for r in after_reshard_rows if r["id"] == target["id"]), None)
    slots_moved = (target_after["slot_count"] - target_slots_before) if target_after else 0
    limiter_after_reshard = _limiter_works_after("cluster:ha:reshard")

    checks = {
        "initial_3_masters_3_replicas": before["master_count"] == 3
        and before["replica_count"] == 3,
        "initial_every_master_has_replica": before["masters_with_replica"] == 3,
        "failover_replica_promoted": became_swapped,
        "failover_still_3_masters": after_failover["master_count"] == 3,
        "limiter_works_after_failover": limiter_after_failover,
        "reshard_command_ok": reshard.returncode == 0 and slots_moved == 1000,
        "slots_total_still_16384": after_reshard["total_slots"] == 16384,
        "limiter_works_after_reshard": limiter_after_reshard,
    }
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "initial": before,
        "failover": {
            "master_port": master["port"],
            "replica_port": replica["port"],
            "elapsed_s": failover_elapsed,
            "swapped": became_swapped,
            "topology_after": after_failover,
            "limiter_after_ok": limiter_after_failover,
        },
        "reshard": {
            "from_port": source["port"],
            "to_port": target["port"],
            "from_slots_before": source_slots_before,
            "to_slots_before": target_slots_before,
            "from_slots_after": source_after["slot_count"] if source_after else None,
            "to_slots_after": target_after["slot_count"] if target_after else None,
            "slots_moved": slots_moved,
            "returncode": reshard.returncode,
            "stdout_tail": reshard.stdout[-800:],
            "stderr_tail": reshard.stderr[-400:],
            "topology_after": after_reshard,
            "limiter_after_ok": limiter_after_reshard,
        },
        "checks": checks,
        "passed": all(checks.values()),
    }
    out = ROOT / "evaluation" / "results" / "redis-cluster-ha.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
