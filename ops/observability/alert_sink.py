"""最小 Alertmanager webhook 接收器 + 钉钉转发器（本机验收用）。

- POST /fridgechef-alert：Alertmanager webhook 载荷（JSON），追加到内存列表并写 JSONL；
  若设置了 DINGTALK_WEBHOOK_URL，则转成钉钉 markdown 机器人载荷再 POST 过去（compose 默认指向本服务的
  /dingtalk-mock 以便本地验通；生产把 DINGTALK_WEBHOOK_URL 换成真实群机器人地址即可）；
- POST /dingtalk-mock：本地假钉钉端点，记录收到的 markdown 载荷；
- GET /alerts：返回已收到的 Alertmanager 载荷（含 firing / resolved 通知）；
- GET /dingtalk：返回钉钉转发/假端点记录；
- GET /health：健康检查。

由 docker compose 的 alert-sink 服务（python:3.12-alpine）运行，端口 19094。
"""

from __future__ import annotations

import json
import os
import threading
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOCK = threading.Lock()
ALERT_RECORDS: list[dict] = []
DINGTALK_RECORDS: list[dict] = []
DINGTALK_FORWARDS: list[dict] = []
FILE_PATH = Path(os.environ.get("ALERT_SINK_FILE", "/data/alerts.jsonl"))
DINGTALK_WEBHOOK_URL = os.environ.get("DINGTALK_WEBHOOK_URL", "").strip()


def build_dingtalk_payload(alertmanager_payload: dict) -> dict:
    """把 Alertmanager webhook JSON 转成钉钉 markdown 机器人报文。"""
    alerts = alertmanager_payload.get("alerts") or []
    status = str(alertmanager_payload.get("status") or "unknown")
    names = sorted(
        {
            str((alert.get("labels") or {}).get("alertname") or "unknown")
            for alert in alerts
        }
    )
    title = f"[FridgeChef] {status.upper()}: {', '.join(names) or 'alert'}"
    lines = [f"### {title}"]
    for alert in alerts[:10]:
        labels = alert.get("labels") or {}
        annotations = alert.get("annotations") or {}
        lines.append(
            f"- **{labels.get('alertname', 'unknown')}** ({alert.get('status', status)}): "
            f"{annotations.get('summary', '')}"
        )
        description = annotations.get("description", "")
        if description:
            lines.append(f"  - {description}")
    return {"msgtype": "markdown", "markdown": {"title": title, "text": "\n".join(lines)}}


def _forward_to_dingtalk(payload: dict) -> dict:
    if not DINGTALK_WEBHOOK_URL:
        return {"sent": False, "reason": "DINGTALK_WEBHOOK_URL 未设置"}
    dingtalk_payload = build_dingtalk_payload(payload)
    body = json.dumps(dingtalk_payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        DINGTALK_WEBHOOK_URL,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            text = response.read().decode("utf-8", "replace")
        record = {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "url": DINGTALK_WEBHOOK_URL,
            "ok": True,
            "status": response.status,
            "response": text[:200],
        }
    except Exception as error:  # noqa: BLE001
        record = {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "url": DINGTALK_WEBHOOK_URL,
            "ok": False,
            "error": str(error)[:200],
        }
    with LOCK:
        DINGTALK_FORWARDS.append(record)
    return record


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict | None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/health"):
            self._json(200, {"status": "ok"})
            return
        if self.path.startswith("/alerts"):
            with LOCK:
                alerts = list(ALERT_RECORDS)
            self._json(200, {"count": len(alerts), "alerts": alerts})
            return
        if self.path.startswith("/dingtalk"):
            with LOCK:
                records = list(DINGTALK_RECORDS)
                forwards = list(DINGTALK_FORWARDS)
            self._json(
                200,
                {"count": len(records), "records": records, "forwards": forwards},
            )
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.startswith("/dingtalk-mock"):
            payload = self._read_json()
            if payload is None:
                self._json(400, {"error": "invalid json"})
                return
            record = {
                "received_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "payload": payload,
            }
            with LOCK:
                DINGTALK_RECORDS.append(record)
            self._json(200, {"errcode": 0, "errmsg": "ok"})
            return
        if not self.path.startswith("/fridgechef-alert"):
            self._json(404, {"error": "not found"})
            return
        payload = self._read_json()
        if payload is None:
            self._json(400, {"error": "invalid json"})
            return
        record = {
            "received_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "payload": payload,
        }
        with LOCK:
            ALERT_RECORDS.append(record)
            if len(ALERT_RECORDS) > 200:
                del ALERT_RECORDS[:-200]
            try:
                FILE_PATH.parent.mkdir(parents=True, exist_ok=True)
                with FILE_PATH.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            except OSError:
                pass
        record["dingtalk_forward"] = _forward_to_dingtalk(payload)
        self._json(200, {"status": "ok"})

    def log_message(self, *_args: object) -> None:
        return


def main() -> None:
    port = int(os.environ.get("ALERT_SINK_PORT", "19094"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"alert sink listening on 0.0.0.0:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
