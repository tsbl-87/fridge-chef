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
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROMETHEUS = os.environ.get("FRIDGECHEF_PROMETHEUS_URL", "http://127.0.0.1:19090")
ALERTMANAGER = os.environ.get("FRIDGECHEF_ALERTMANAGER_URL", "http://127.0.0.1:19093")
ALERTMANAGER2 = os.environ.get("FRIDGECHEF_ALERTMANAGER2_URL", "http://127.0.0.1:19095")
MAILPIT = os.environ.get("FRIDGECHEF_MAILPIT_URL", "http://127.0.0.1:18026")
GRAFANA = os.environ.get("FRIDGECHEF_GRAFANA_URL", "http://127.0.0.1:13000")
COLLECTOR = os.environ.get("FRIDGECHEF_COLLECTOR_URL", "http://127.0.0.1:18888")
TEMPO = os.environ.get("FRIDGECHEF_TEMPO_URL", "http://127.0.0.1:13200")
SINK = os.environ.get("FRIDGECHEF_ALERT_SINK_URL", "http://127.0.0.1:19094")
APP_URL = os.environ.get("FRIDGECHEF_APP_URL", "http://127.0.0.1:8000")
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
    am_alerts_2 = _json(f"{ALERTMANAGER2}/api/v2/alerts")
    am_status_1 = _json(f"{ALERTMANAGER}/api/v2/status")
    am_status_2 = _json(f"{ALERTMANAGER2}/api/v2/status")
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

    # 钉钉转发：alert-sink 转成的 markdown 机器人载荷（compose 默认打到 /dingtalk-mock）。
    dingtalk_body = _json(f"{SINK}/dingtalk")
    dingtalk_records = (
        (dingtalk_body.get("records") or []) if isinstance(dingtalk_body, dict) else []
    )
    dingtalk_titles = [
        ((record.get("payload") or {}).get("markdown") or {}).get("title")
        for record in dingtalk_records
    ]
    dingtalk_ok = any(
        title and "FridgeChef" in title and "FIRING" in title for title in dingtalk_titles
    )

    # 邮件：Mailpit 本地 SMTP 收件箱 API。
    mailpit_messages = _json(f"{MAILPIT}/api/v1/messages").get("messages") or []
    email_subjects = [message.get("Subject", "") for message in mailpit_messages]
    email_delivered = any(
        "FridgeChef" in subject and "FIRING" in subject for subject in email_subjects
    )

    # Alertmanager HA：两个实例的 gossip cluster 状态与 active alerts。
    cluster_1 = (am_status_1.get("cluster") or {}) if isinstance(am_status_1, dict) else {}
    cluster_2 = (am_status_2.get("cluster") or {}) if isinstance(am_status_2, dict) else {}
    ha_peers_1 = len(cluster_1.get("peers") or [])
    ha_peers_2 = len(cluster_2.get("peers") or [])
    am2_names = {
        alert.get("labels", {}).get("alertname") for alert in am_alerts_2
    }
    ha_both_see_alert = "FridgeChefRateLimitedSpike" in am2_names and any(
        a["alertname"] == "FridgeChefRateLimitedSpike" and a["status"] == "active"
        for a in am_alert_rows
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
    alerts_dashboard_found = next(
        (d for d in dashboards if d.get("uid") == "fridgechef-alerts"), None
    )
    alerts_panel_count = 0
    if alerts_dashboard_found:
        alerts_detail = _json(
            f"{GRAFANA}/api/dashboards/uid/fridgechef-alerts", grafana_headers
        )
        alerts_panel_count = len((alerts_detail.get("dashboard") or {}).get("panels") or [])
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
    tail_sampling_lines = [
        line
        for line in collector_metrics.splitlines()
        if "tail_sampling" in line and not line.startswith("#")
    ]

    # Tempo：持久化 trace 查询（tail sampling 50% 保留，所以发 8 个请求拿 X-Trace-ID，能被 Tempo 查到即可）。
    try:
        tempo_search = _json(f"{TEMPO}/api/search?limit=20")
        tempo_traces = tempo_search.get("traces") or []
    except Exception as error:  # noqa: BLE001
        tempo_search = {"error": str(error)}
        tempo_traces = []
    probed_trace_ids: list[str] = []
    for index in range(8):
        try:
            probe_request = urllib.request.Request(
                f"{APP_URL}/api/health",
                headers={"X-Request-ID": f"stack-tempo-{index}-{int(time.time())}"},
            )
            with urllib.request.urlopen(probe_request, timeout=5) as probe_response:
                probe_trace_id = probe_response.headers.get("X-Trace-ID")
                if probe_trace_id:
                    probed_trace_ids.append(probe_trace_id)
        except Exception:  # noqa: BLE001
            continue
    tempo_found = None
    for _ in range(20):
        for probe_trace_id in probed_trace_ids:
            try:
                trace_detail = _json(f"{TEMPO}/api/traces/{probe_trace_id}")
            except Exception:  # noqa: BLE001
                continue
            batches = trace_detail.get("batches") or []
            if batches:
                tempo_found = {"trace_id": probe_trace_id, "batch_count": len(batches)}
                break
        if tempo_found:
            break
        time.sleep(1)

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
        "grafana_alerts_dashboard_loaded": bool(alerts_dashboard_found)
        and alerts_panel_count >= 5,
        "alertmanager_ha_peers": ha_peers_1 >= 1 and ha_peers_2 >= 1,
        "alertmanager_ha_both_see_alert": ha_both_see_alert,
        "email_delivered": email_delivered,
        "dingtalk_forward_ok": dingtalk_ok,
        "tempo_trace_persisted": tempo_found is not None,
        "tail_sampling_active": bool(tail_sampling_lines),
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
        "alertmanager_ha": {
            "alertmanager": {
                "cluster": cluster_1,
                "alert_names": sorted(
                    {a.get("labels", {}).get("alertname") for a in am_alerts}
                ),
            },
            "alertmanager2": {
                "cluster": cluster_2,
                "alert_names": sorted(am2_names),
            },
            "peers_1": ha_peers_1,
            "peers_2": ha_peers_2,
        },
        "email": {
            "mailpit": MAILPIT,
            "message_count": len(mailpit_messages),
            "subjects": email_subjects[:20],
        },
        "dingtalk": {
            "count": len(dingtalk_records),
            "titles": dingtalk_titles[:20],
            "payloads": [
                (record.get("payload") or {}).get("markdown", {})
                for record in dingtalk_records[:2]
            ],
            "forward_records": dingtalk_body.get("forwards", [])
            if isinstance(dingtalk_body, dict)
            else [],
        },
        "grafana_alerts_dashboard": {
            "uid": "fridgechef-alerts",
            "panel_count": alerts_panel_count,
        },
        "tempo": {
            "url": TEMPO,
            "search_traces_found": len(tempo_traces),
            "search_error": tempo_search.get("error") if isinstance(tempo_search, dict) else None,
            "probed_trace_ids": probed_trace_ids,
            "persisted_trace": tempo_found,
        },
        "tail_sampling_metric_lines": tail_sampling_lines[:20],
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
