r"""T-129 可观测性栈验收：查询 Prometheus targets / rules / alerts 与 Alertmanager alerts 并存档。

前置：应用（8000，METRICS_SCRAPE_TOKEN 与 ops/observability/.run/scrape_token 一致）+
      docker compose -f ops/observability/docker-compose.yml up -d 已启动。
用法：.\.venv\Scripts\python.exe scripts\observability_stack_check.py
输出：evaluation/results/observability-stack-check.json
"""

from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROMETHEUS = "http://127.0.0.1:19090"
ALERTMANAGER = "http://127.0.0.1:19093"


def _get(url: str):
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> int:
    targets = _get(f"{PROMETHEUS}/api/v1/targets")["data"]["activeTargets"]
    rules = _get(f"{PROMETHEUS}/api/v1/rules")["data"]["groups"]
    prom_alerts = _get(f"{PROMETHEUS}/api/v1/alerts")["data"]["alerts"]
    am_alerts = _get(f"{ALERTMANAGER}/api/v2/alerts")
    am_active = _get(f"{PROMETHEUS}/api/v1/alertmanagers")["data"]["activeAlertmanagers"]
    query = _get(
        f"{PROMETHEUS}/api/v1/query?"
        + urllib.parse.urlencode({"query": "fridgechef_requests_total"})
    )["data"]["result"]

    target_rows = [
        {
            "scrapePool": target.get("scrapePool"),
            "scrapeUrl": target.get("scrapeUrl"),
            "health": target.get("health"),
            "lastError": target.get("lastError"),
        }
        for target in targets
    ]
    rule_rows = [
        {
            "group": group.get("name"),
            "name": rule.get("name"),
            "state": rule.get("state"),
            "health": rule.get("health"),
            "lastError": rule.get("lastError"),
        }
        for group in rules
        for rule in group.get("rules", [])
    ]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "prometheus": PROMETHEUS,
        "alertmanager": ALERTMANAGER,
        "targets": target_rows,
        "rules": rule_rows,
        "prometheus_alerts": [
            {"alertname": alert.get("labels", {}).get("alertname"), "state": alert.get("state")}
            for alert in prom_alerts
        ],
        "alertmanager_alerts": [
            {
                "alertname": alert.get("labels", {}).get("alertname"),
                "status": (alert.get("status") or {}).get("state"),
                "summary": (alert.get("annotations") or {}).get("summary"),
            }
            for alert in am_alerts
        ],
        "active_alertmanagers": len(am_active),
        "requests_total_series": len(query),
        "checks": {
            "target_up": any(t["health"] == "up" for t in target_rows),
            "alertmanager_connected": len(am_active) >= 1,
            "rules_loaded": len(rule_rows) >= 5,
            "prometheus_has_metrics": len(query) >= 1,
            "alert_fired_and_routed": any(
                (alert.get("status") or {}).get("state") == "active"
                for alert in am_alerts
            ),
        },
    }
    report["passed"] = (
        report["checks"]["target_up"]
        and report["checks"]["alertmanager_connected"]
        and report["checks"]["rules_loaded"]
        and report["checks"]["prometheus_has_metrics"]
    )
    out = ROOT / "evaluation" / "results" / "observability-stack-check.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
