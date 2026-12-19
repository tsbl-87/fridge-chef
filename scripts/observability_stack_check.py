r"""T-129/T-131/T-132/T-133 可观测性栈验收：Prometheus targets/rules/alerts、Alertmanager、
webhook 接收器（alert-sink）、Grafana 看板/数据源、OTel Collector 接收 span 计数。

前置：应用（8000，METRICS_SCRAPE_TOKEN 与 ops/observability/.run/scrape_token 一致，OTEL_ENABLED=1 且
       OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:14318/v1/traces）+ compose 栈已启动。
用法：.\.venv\Scripts\python.exe scripts\observability_stack_check.py
输出：evaluation/results/observability-stack-check.json
"""

from __future__ import annotations

import base64
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROMETHEUS = os.environ.get("FRIDGECHEF_PROMETHEUS_URL", "http://127.0.0.1:19090")
ALERTMANAGER = os.environ.get("FRIDGECHEF_ALERTMANAGER_URL", "http://127.0.0.1:19093")
GRAFANA = os.environ.get("FRIDGECHEF_GRAFANA_URL", "http://127.0.0.1:13000")
COLLECTOR = os.environ.get("FRIDGECHEF_COLLECTOR_URL", "http://127.0.0.1:18888")
SINK = os.environ.get("FRIDGECHEF_ALERT_SINK_URL", "http://127.0.0.1:19094")
GRAFANA_USER = os.environ.get("GRAFANA_USER", "admin")
GRAFANA_PASSWORD = os.environ.get("GRAFANA_PASSWORD", "fridgechef-admin")


def _get(url: str, headers: dict[str, str] | None = None) -> bytes:
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read()


def _json(url: str, headers: dict[str, str] | None = None):
    return json.loads(_get(url, headers).decode("utf-8"))


def _grafana_headers() -> dict[str, str]:
    token = base64.b64encode(f"{GRAFANA_USER}:{GRAFANA_PASSWORD}".encode("utf-8")).decode("ascii")
    return {"Authorization": "Basic " + token}


def main() -> int:
    targets = _json(f"{PROMETHEUS}/api/v1/targets")["data"]["activeTargets"]
    rules = _json(f"{PROMETHEUS}/api/v1/rules")["data"]["groups"]
    prom_alerts = _json(f"{PROMETHEUS}/api/v1/alerts")["data"]["alerts"]
    am_alerts = _json(f"{ALERTMANAGER}/api/v2/alerts")
    am_active = _json(f"{PROMETHEUS}/api/v1/alertmanagers")["data"]["activeAlertmanagers"]
    query = _json(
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
    prom_alert_rows = [
        {"alertname": alert.get("labels", {}).get("alertname"), "state": alert.get("state")}
        for alert in prom_alerts
    ]
    am_alert_rows = [
        {
            "alertname": alert.get("labels", {}).get("alertname"),
            "status": (alert.get("status") or {}).get("state"),
            "summary": (alert.get("annotations") or {}).get("summary"),
        }
        for alert in am_alerts
    ]

    # alert-sink：Alertmanager webhook 实际投递到的载荷。
    try:
        sink_body = _json(f"{SINK}/alerts")
        sink_records = sink_body.get("alerts") or []
    except Exception as error:  # noqa: BLE001
        sink_body = {"error": str(error), "alerts": []}
        sink_records = []
    sink_alerts = [
        {
            "received_at": record.get("received_at"),
            "status": alert.get("status"),
            "alertname": alert.get("labels", {}).get("alertname"),
        }
        for record in sink_records
        for alert in (record.get("payload") or {}).get("alerts", [])
    ]
    webhook_delivered = any(
        row["alertname"] == "FridgeChefRateLimitedSpike" and row["status"] == "firing"
        for row in sink_alerts
    )

    # Grafana：健康、看板 provision、Prometheus 数据源代理查询。
    grafana_health = _json(f"{GRAFANA}/api/health")
    grafana_headers = _grafana_headers()
    dashboards = _json(
        f"{GRAFANA}/api/search?"
        + urllib.parse.urlencode({"type": "dash-db", "query": "FridgeChef"}),
        grafana_headers,
    )
    dashboard_found = next(
        (d for d in dashboards if d.get("uid") == "fridgechef-overview"), None
    )
    dashboard_detail = (
        _json(f"{GRAFANA}/api/dashboards/uid/fridgechef-overview", grafana_headers)
        if dashboard_found
        else {}
    )
    panel_count = len((dashboard_detail.get("dashboard") or {}).get("panels") or [])
    ds_query = _json(
        f"{GRAFANA}/api/datasources/proxy/uid/fridgechef-prom/api/v1/query?"
        + urllib.parse.urlencode({"query": "sum(fridgechef_requests_total)"}),
        grafana_headers,
    )
    ds_query_ok = ds_query.get("status") == "success" and bool(ds_query.get("data", {}).get("result"))
    ds_value = None
    if ds_query_ok:
        try:
            ds_value = float(ds_query["data"]["result"][0]["value"][1])
        except (KeyError, IndexError, ValueError):
            ds_value = None

    # OTel Collector：从它自身 telemetry 指标里读 receiver accepted spans 计数。
    collector_metrics = _get(f"{COLLECTOR}/metrics").decode("utf-8", "replace")
    accepted_lines = [
        line
        for line in collector_metrics.splitlines()
        if "accepted_spans" in line and not line.startswith("#")
    ]
    accepted_spans = 0.0
    for line in accepted_lines:
        parts = line.rsplit(" ", 1)
        if len(parts) == 2:
            try:
                accepted_spans = max(accepted_spans, float(parts[1]))
            except ValueError:
                pass

    checks = {
        "target_up": any(t["health"] == "up" for t in target_rows),
        "alertmanager_connected": len(am_active) >= 1,
        "rules_loaded": len(rule_rows) >= 5,
        "prometheus_has_metrics": len(query) >= 1,
        "alert_fired_and_routed": any(a["status"] == "active" for a in am_alert_rows),
        "webhook_delivered": webhook_delivered,
        "grafana_healthy": grafana_health.get("database") == "ok",
        "grafana_dashboard_loaded": bool(dashboard_found) and panel_count >= 8,
        "grafana_datasource_query_ok": ds_query_ok,
        "collector_received_spans": accepted_spans > 0,
    }
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "prometheus": PROMETHEUS,
        "alertmanager": ALERTMANAGER,
        "grafana": GRAFANA,
        "collector": COLLECTOR,
        "alert_sink": SINK,
        "targets": target_rows,
        "rules": rule_rows,
        "prometheus_alerts": prom_alert_rows,
        "alertmanager_alerts": am_alert_rows,
        "active_alertmanagers": len(am_active),
        "requests_total_series": len(query),
        "sink": {"count": len(sink_records), "alerts": sink_alerts[:20]},
        "grafana_summary": {
            "health": grafana_health,
            "dashboard_uid": "fridgechef-overview",
            "dashboard_title": (dashboard_detail.get("dashboard") or {}).get("title"),
            "panel_count": panel_count,
            "datasource_query_value": ds_value,
        },
        "collector_accepted_spans": accepted_spans,
        "collector_accepted_span_lines": accepted_lines[:5],
        "checks": checks,
    }
    report["passed"] = all(checks.values())
    out = ROOT / "evaluation" / "results" / "observability-stack-check.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
