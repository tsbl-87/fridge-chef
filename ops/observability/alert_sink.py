"""最小 Alertmanager webhook 接收器（本机验收「真正发送通知」用）。

- POST /fridgechef-alert：Alertmanager webhook 载荷（JSON），追加到内存列表并写 JSONL；
- GET /alerts：返回已收到的载荷（含 firing / resolved 通知）；
- GET /health：健康检查。

由 docker compose 的 alert-sink 服务（python:3.12-alpine）运行，端口 19094。
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOCK = threading.Lock()
ALERT_RECORDS: list[dict] = []
FILE_PATH = Path(os.environ.get("ALERT_SINK_FILE", "/data/alerts.jsonl"))


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/health"):
            self._json(200, {"status": "ok"})
            return
        if self.path.startswith("/alerts"):
            with LOCK:
                alerts = list(ALERT_RECORDS)
            self._json(200, {"count": len(alerts), "alerts": alerts})
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self.path.startswith("/fridgechef-alert"):
            self._json(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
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
