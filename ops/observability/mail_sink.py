"""最小 SMTP 收件器 + 邮件查看 API（本地验收 Alertmanager 邮件通知用，无第三方依赖）。

- SMTP 监听 1025（容器内）：够 Alertmanager 使用的明文 SMTP（EHLO/HELO/MAIL/RCPT/DATA/QUIT，无 TLS/AUTH）；
- HTTP 监听 8025（宿主映射 18026）：
    GET /api/health
    GET /api/v1/messages          → {"total", "messages":[{"ID","Subject","From","To","Created"}]}
    GET /api/v1/message/{id}      → 单封（含 Text/HTML）
  API 形状尽量对齐 Mailpit，方便脚本查询。
由 docker compose 的 mail-sink 服务（python:3.12-alpine）运行。
"""

from __future__ import annotations

import json
import re
import socketserver
import threading
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()
MESSAGES: list[dict] = []
SMTP_PORT = 1025
HTTP_PORT = 8025
HOSTNAME = b"fridgechef-mail-sink"


def _reply(wfile, code: int, lines: list[str]) -> None:
    for index, line in enumerate(lines):
        separator = " " if index == len(lines) - 1 else "-"
        wfile.write(f"{code}{separator}{line}\r\n".encode("utf-8"))
    wfile.flush()


class SMTPHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        self.wfile.write(b"220 fridgechef-mail-sink ESMTP ready\r\n")
        self.wfile.flush()
        mail_from = ""
        rcpts: list[str] = []
        in_data = False
        data_lines: list[bytes] = []
        while True:
            raw_line = self.rfile.readline()
            if not raw_line:
                break
            text = raw_line.decode("utf-8", "replace").rstrip("\r\n")
            if in_data:
                if text == ".":
                    self._store(data_lines, mail_from, rcpts)
                    _reply(self.wfile, 250, ["2.0.0 OK queued"])
                    in_data = False
                    data_lines = []
                else:
                    if text.startswith(".."):
                        text = text[1:]
                    data_lines.append(text.encode("utf-8", "replace"))
                continue
            upper = text.upper()
            if upper.startswith("EHLO"):
                _reply(
                    self.wfile,
                    250,
                    [
                        HOSTNAME.decode(),
                        "SIZE 10485760",
                        "8BITMIME",
                    ],
                )
            elif upper.startswith("HELO"):
                _reply(self.wfile, 250, [HOSTNAME.decode()])
            elif upper.startswith("MAIL FROM:"):
                mail_from = text.split(":", 1)[1].strip().strip("<>").split(" ")[0]
                _reply(self.wfile, 250, ["2.1.0 OK"])
            elif upper.startswith("RCPT TO:"):
                rcpt = text.split(":", 1)[1].strip().strip("<>").split(" ")[0]
                rcpts.append(rcpt)
                _reply(self.wfile, 250, ["2.1.5 OK"])
            elif upper == "DATA":
                in_data = True
                _reply(self.wfile, 354, ["End data with <CR><LF>.<CR><LF>"])
            elif upper == "QUIT":
                _reply(self.wfile, 221, ["2.0.0 Bye"])
                break
            elif upper in {"RSET", "NOOP"}:
                _reply(self.wfile, 250, ["2.0.0 OK"])
            else:
                _reply(self.wfile, 250, ["2.0.0 OK"])

    def _store(self, lines: list[bytes], mail_from: str, rcpts: list[str]) -> None:
        raw = b"\r\n".join(lines)
        subject = ""
        text_body = ""
        html_body = ""
        try:
            message = BytesParser(policy=policy.default).parsebytes(raw)
            subject = str(message.get("Subject", ""))
            for part in message.walk():
                content_type = part.get_content_type()
                if content_type == "text/plain":
                    text_body = str(part.get_content())[:5000]
                elif content_type == "text/html":
                    html_body = str(part.get_content())[:5000]
        except Exception as error:  # noqa: BLE001
            text_body = f"<parse error: {error}>"
        record = {
            "ID": len(MESSAGES) + 1,
            "Subject": subject,
            "From": mail_from,
            "To": rcpts,
            "Created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "Text": text_body,
            "HTML": html_body,
            "Size": len(raw),
        }
        with LOCK:
            MESSAGES.append(record)


class SMTPThreadingServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


class HTTPHandler(BaseHTTPRequestHandler):
    def _json(self, status: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/api/health"):
            self._json(200, {"status": "ok"})
            return
        if self.path.startswith("/api/v1/messages"):
            with LOCK:
                messages = list(MESSAGES)
            self._json(
                200,
                {
                    "total": len(messages),
                    "count": len(messages),
                    "start": 0,
                    "messages": [
                        {key: message[key] for key in ("ID", "Subject", "From", "To", "Created", "Size")}
                        for message in messages
                    ],
                },
            )
            return
        match = re.match(r"^/api/v1/message/(\d+)", self.path)
        if match:
            wanted = int(match.group(1))
            with LOCK:
                message = next((m for m in MESSAGES if m["ID"] == wanted), None)
            if message is None:
                self._json(404, {"error": "not found"})
            else:
                self._json(200, message)
            return
        self._json(404, {"error": "not found"})

    def log_message(self, *_args: object) -> None:
        return


def main() -> None:
    smtp_server = SMTPThreadingServer(("0.0.0.0", SMTP_PORT), SMTPHandler)
    threading.Thread(target=smtp_server.serve_forever, daemon=True).start()
    print(f"SMTP sink on 0.0.0.0:{SMTP_PORT}; HTTP on 0.0.0.0:{HTTP_PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", HTTP_PORT), HTTPHandler).serve_forever()


if __name__ == "__main__":
    main()
