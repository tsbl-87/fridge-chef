"""可观测性 v2：访问日志 JSON formatter 与结构化事件辅助。

- `LOG_JSON=1` 时把 `fridgechef.access` 的 handler 换成单行 JSON；
- 字段：ts / level / logger / event / request_id / method / path / status / duration_ms /
  user_id（仅已认证请求）/ auth_source / client_ip（如有）。
- 不记录请求体、query、密码或 token。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

ACCESS_LOGGER_NAME = "fridgechef.access"
_TEXT_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
_STANDARD_ATTRS = frozenset(vars(logging.makeLogRecord({})).keys()) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    """把 LogRecord（含 extra 字段）序列化成一行 JSON。"""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "event": getattr(record, "event", None) or "log",
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key in _STANDARD_ATTRS or key.startswith("_") or key in payload:
                continue
            payload[key] = value
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(json_logs: bool) -> None:
    """按开关配置 access logger 的 formatter；其它 logger 保持不变。"""
    access_log = logging.getLogger(ACCESS_LOGGER_NAME)
    formatter = JsonFormatter() if json_logs else logging.Formatter(_TEXT_FORMAT)
    for handler in access_log.handlers:
        handler.setFormatter(formatter)


def access_event_fields(
    *,
    event: str,
    request_id: str,
    method: str,
    path: str,
    status: int,
    duration_ms: float,
    user_id: int | None = None,
    auth_source: str | None = None,
    client_ip: str | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """构造 JSON 日志 / 测试共用的字段字典（不含 query、body、token）。"""
    fields: dict[str, Any] = {
        "event": event,
        "request_id": request_id,
        "method": method,
        "path": path,
        "status": int(status),
        "duration_ms": round(float(duration_ms), 1),
    }
    if user_id is not None:
        fields["user_id"] = int(user_id)
        if auth_source:
            fields["auth_source"] = auth_source
    if client_ip:
        fields["client_ip"] = client_ip
    if trace_id:
        fields["trace_id"] = trace_id
    return fields
