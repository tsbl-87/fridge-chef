"""轻量进程内运行指标：请求延迟/状态、LLM 用量与错误、工具调用；多 worker 用 Prometheus 聚合。"""

from __future__ import annotations

import os
import threading
import time
from collections import Counter, deque
from typing import Any


def _number(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def extract_usage_tokens(usage: dict[str, Any] | None) -> dict[str, int]:
    """把 OpenAI 兼容 usage 归一成 prompt / completion / cached 三项计数。"""
    data = usage or {}
    details = data.get("prompt_tokens_details") or {}
    return {
        "prompt_tokens": _number(data.get("prompt_tokens")),
        "completion_tokens": _number(data.get("completion_tokens")),
        "cached_prompt_tokens": _number(
            data.get("prompt_cache_hit_tokens") or details.get("cached_tokens")
        ),
    }


class Metrics:
    def __init__(self, max_samples: int = 2000) -> None:
        self._lock = threading.Lock()
        self._started = time.monotonic()
        self._pid = os.getpid()
        # 多 worker（同端口、多个进程）时用来区分 Prometheus series；可用 env 显式指定。
        self._worker_id = os.environ.get("FRIDGECHEF_WORKER_ID") or str(self._pid)
        self._max_samples = max_samples
        self._duration_samples: deque[float] = deque(maxlen=max_samples)
        self._requests_total = 0
        self._status_counts: Counter[str] = Counter()
        self._feedback_helpful = 0
        self._feedback_unhelpful = 0
        self._llm_calls = 0
        self._prompt_tokens = 0
        self._completion_tokens = 0
        self._cached_prompt_tokens = 0
        self._llm_models: Counter[str] = Counter()
        self._llm_errors: Counter[str] = Counter()
        self._tool_calls = 0
        self._tool_errors = 0
        self._tool_duration_ms = 0.0
        self._tool_by_name: Counter[str] = Counter()
        self._vision_calls: Counter[str] = Counter()
        self._vision_failures: Counter[str] = Counter()
        self._llm_first_token_ms: dict[str, deque[float]] = {}
        self._plan_checks = 0
        self._plan_passes = 0
        self._plan_kinds: Counter[str] = Counter()
        self._feedback_helpful = 0
        self._feedback_unhelpful = 0

    def record_feedback(self, helpful: bool) -> None:
        """T-158 回答质量反馈（点赞/点踩），只在本进程聚合，长期计数在 AuditEvent。"""
        with self._lock:
            if helpful:
                self._feedback_helpful += 1
            else:
                self._feedback_unhelpful += 1

    def record_request(self, status: int, duration_ms: float) -> None:
        with self._lock:
            self._requests_total += 1
            self._status_counts[str(int(status))] += 1
            self._duration_samples.append(round(float(duration_ms), 3))

    def record_llm_usage(self, model: str, usage: dict[str, Any] | None) -> None:
        tokens = extract_usage_tokens(usage)
        prompt = tokens["prompt_tokens"]
        completion = tokens["completion_tokens"]
        cached = tokens["cached_prompt_tokens"]
        with self._lock:
            self._llm_calls += 1
            self._llm_models[model or "unknown"] += 1
            self._prompt_tokens += prompt
            self._completion_tokens += completion
            self._cached_prompt_tokens += cached

    def record_llm_first_token(self, model: str, duration_ms: float) -> None:
        """从发起流式请求到收到第一个 delta 的耗时（毫秒）；只在本进程聚合。"""
        with self._lock:
            samples = self._llm_first_token_ms.setdefault(model or "unknown", deque(maxlen=500))
            samples.append(round(float(duration_ms), 1))

    def record_plan_check(self, kind: str, ok: bool) -> None:
        """显式规划-验证结果计数（kind 为任务类型）。"""
        with self._lock:
            self._plan_checks += 1
            if ok:
                self._plan_passes += 1
            self._plan_kinds[kind or "unknown"] += 1

    def record_llm_error(self, kind: str) -> None:
        """LLM 调用失败（LLMNotConfigured / LLMError 等）的分类计数。"""
        with self._lock:
            self._llm_errors[kind or "unknown"] += 1

    def record_tool_call(self, name: str, duration_ms: float, *, ok: bool = True) -> None:
        with self._lock:
            self._tool_calls += 1
            self._tool_by_name[name or "unknown"] += 1
            self._tool_duration_ms += max(0.0, float(duration_ms))
            if not ok:
                self._tool_errors += 1

    def record_vision(self, operation: str, outcome: str, duration_ms: float, *, failure_cause: str = "") -> None:
        """视觉模型调用结果/失败原因/延迟（不含图片内容与用户数据）。"""
        with self._lock:
            op = operation or "vision"
            self._last_vision = getattr(self, "_last_vision", 0.0) + max(0.0, float(duration_ms))
            self._vision_calls[f"{op}:{outcome}"] += 1
            if outcome not in {"ok"}:
                self._vision_failures[f"{op}:{failure_cause or outcome}"] += 1

    @staticmethod
    def _percentile(values: list[float], percentile: float) -> float | None:
        if not values:
            return None
        ordered = sorted(values)
        index = min(len(ordered) - 1, int(len(ordered) * percentile + 0.999999))
        return ordered[index]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            durations = list(self._duration_samples)
            by_status = dict(self._status_counts)
            tool_calls = self._tool_calls
            first_token_samples = [
                sample
                for samples in self._llm_first_token_ms.values()
                for sample in samples
            ]
            return {
                "uptime_seconds": round(time.monotonic() - self._started, 3),
                "requests": {
                    "total": self._requests_total,
                    "by_status": by_status,
                    "rate_limited": int(self._status_counts.get("429", 0)),
                    "server_errors": sum(
                        count for key, count in by_status.items() if key.startswith("5")
                    ),
                    "latency_ms": {
                        "samples": len(durations),
                        "p50": self._percentile(durations, 0.50),
                        "p95": self._percentile(durations, 0.95),
                        "max": max(durations) if durations else None,
                    },
                },
                "llm": {
                    "calls": self._llm_calls,
                    "by_model": dict(self._llm_models),
                    "prompt_tokens": self._prompt_tokens,
                    "completion_tokens": self._completion_tokens,
                    "cached_prompt_tokens": self._cached_prompt_tokens,
                    "errors": dict(self._llm_errors),
                    "errors_total": sum(self._llm_errors.values()),
                    "first_token_ms": {
                        "samples": len(first_token_samples),
                        "p50": self._percentile(first_token_samples, 0.50),
                        "p95": self._percentile(first_token_samples, 0.95),
                        "max": max(first_token_samples) if first_token_samples else None,
                    },
                },
                "plans": {
                    "checks": self._plan_checks,
                    "passed": self._plan_passes,
                    "by_kind": dict(self._plan_kinds),
                },
                "tools": {
                    "calls": tool_calls,
                    "errors": self._tool_errors,
                    "by_name": dict(self._tool_by_name),
                    "duration_ms_total": round(self._tool_duration_ms, 1),
                    "avg_ms": (
                        round(self._tool_duration_ms / tool_calls, 1) if tool_calls else None
                    ),
                },
                "vision": {
                    "calls": dict(self._vision_calls),
                    "failures": dict(self._vision_failures),
                    "latency_total_ms": round(getattr(self, "_last_vision", 0.0), 1),
                    "avg_ms": (
                        round(getattr(self, "_last_vision", 0.0) / sum(self._vision_calls.values()), 1)
                        if self._vision_calls else None
                    ),
                },
                "feedback": {
                    "helpful": self._feedback_helpful,
                    "unhelpful": self._feedback_unhelpful,
                },
                "scope": "process-local",
                "process": {"pid": self._pid, "worker_id": self._worker_id},
            }

    def reset(self) -> None:
        with self._lock:
            self._started = time.monotonic()
            self._duration_samples.clear()
            self._requests_total = 0
            self._status_counts.clear()
            self._llm_calls = 0
            self._prompt_tokens = 0
            self._completion_tokens = 0
            self._cached_prompt_tokens = 0
            self._llm_models.clear()
            self._llm_errors.clear()
            self._tool_calls = 0
            self._tool_errors = 0
            self._tool_duration_ms = 0.0
            self._tool_by_name.clear()
            self._vision_calls.clear()
            self._vision_failures.clear()
            self._llm_first_token_ms.clear()
            self._plan_checks = 0
            self._plan_passes = 0
            self._plan_kinds.clear()
            self._last_vision = 0.0


def _label(value: Any) -> str:
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def prometheus_text(snapshot: dict[str, Any]) -> str:
    """把 metrics.snapshot()（可带 ai_budget）渲染成 Prometheus text 0.0.4。"""
    lines: list[str] = []
    process = snapshot.get("process") or {}
    worker_label = f'worker_id="{_label(process.get("worker_id", "unknown"))}"'

    def with_worker(labels: str) -> str:
        if not labels:
            return "{" + worker_label + "}"
        if labels.endswith("}"):
            return labels[:-1] + "," + worker_label + "}"
        return labels

    def family(name: str, help_text: str, kind: str, samples: list[tuple[str, Any]]) -> None:
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} {kind}")
        for labels, value in samples:
            if value is None:
                continue
            lines.append(f"{name}{with_worker(labels)} {value}")

    requests = snapshot.get("requests") or {}
    family(
        "fridgechef_requests_total",
        "Total HTTP requests handled by this process, by status code.",
        "counter",
        [
            (f'{{status="{_label(status)}"}}', count)
            for status, count in sorted((requests.get("by_status") or {}).items())
        ],
    )
    latency = requests.get("latency_ms") or {}
    family(
        "fridgechef_request_duration_ms",
        "HTTP request latency quantiles (process-local samples) in milliseconds.",
        "gauge",
        [
            ('{quantile="0.5"}', latency.get("p50")),
            ('{quantile="0.95"}', latency.get("p95")),
            ('{quantile="max"}', latency.get("max")),
        ],
    )
    family(
        "fridgechef_rate_limited_total",
        "Requests rejected with HTTP 429 in this process.",
        "counter",
        [("", requests.get("rate_limited", 0))],
    )
    family(
        "fridgechef_server_errors_total",
        "HTTP 5xx responses in this process.",
        "counter",
        [("", requests.get("server_errors", 0))],
    )
    llm = snapshot.get("llm") or {}
    family(
        "fridgechef_llm_calls_total",
        "LLM calls by model.",
        "counter",
        [
            (f'{{model="{_label(model)}"}}', count)
            for model, count in sorted((llm.get("by_model") or {}).items())
        ],
    )
    family(
        "fridgechef_llm_tokens_total",
        "LLM tokens consumed in this process.",
        "counter",
        [
            ('{kind="prompt"}', llm.get("prompt_tokens", 0)),
            ('{kind="completion"}', llm.get("completion_tokens", 0)),
            ('{kind="cached_prompt"}', llm.get("cached_prompt_tokens", 0)),
        ],
    )
    family(
        "fridgechef_llm_errors_total",
        "LLM failures by exception type.",
        "counter",
        [
            (f'{{kind="{_label(kind)}"}}', count)
            for kind, count in sorted((llm.get("errors") or {}).items())
        ],
    )
    tools = snapshot.get("tools") or {}
    family(
        "fridgechef_tool_calls_total",
        "Agent tool executions by tool name.",
        "counter",
        [
            (f'{{tool="{_label(name)}"}}', count)
            for name, count in sorted((tools.get("by_name") or {}).items())
        ],
    )
    family(
        "fridgechef_tool_errors_total",
        "Agent tool executions that returned an error.",
        "counter",
        [("", tools.get("errors", 0))],
    )
    feedback = snapshot.get("feedback") or {}
    family(
        "fridgechef_feedback_total",
        "User feedback on assistant answers (helpful/unhelpful), process-local.",
        "counter",
        [
            ('{sentiment="helpful"}', feedback.get("helpful", 0)),
            ('{sentiment="unhelpful"}', feedback.get("unhelpful", 0)),
        ],
    )
    vision = snapshot.get("vision") or {}
    family(
        "fridgechef_vision_calls_total",
        "Vision model calls by operation and outcome (process-local).",
        "counter",
        [
            (f'{{operation="{_label(str(key).split(":", 1)[0])}",outcome="{_label(str(key).split(":", 1)[-1])}"}}', count)
            for key, count in sorted((vision.get("calls") or {}).items())
        ],
    )
    family(
        "fridgechef_vision_failures_total",
        "Vision failures by operation and failure cause.",
        "counter",
        [
            (f'{{operation="{_label(str(key).split(":", 1)[0])}",cause="{_label(str(key).split(":", 1)[-1])}"}}', count)
            for key, count in sorted((vision.get("failures") or {}).items())
        ],
    )
    family(
        "fridgechef_uptime_seconds",
        "Process uptime in seconds.",
        "gauge",
        [("", snapshot.get("uptime_seconds", 0))],
    )
    budget = snapshot.get("ai_budget") or {}
    model_token_samples: list[tuple[str, Any]] = []
    model_cost_samples: list[tuple[str, Any]] = []
    for window in ("daily", "monthly"):
        status = budget.get(window) or {}
        if not status:
            continue
        for row in status.get("by_model") or []:
            model_label = _label(row.get("model", "unknown"))
            model_token_samples.extend(
                [
                    (
                        f'{{window="{window}",model="{model_label}",kind="prompt"}}',
                        row.get("prompt_tokens", 0),
                    ),
                    (
                        f'{{window="{window}",model="{model_label}",kind="completion"}}',
                        row.get("completion_tokens", 0),
                    ),
                ]
            )
            model_cost_samples.append(
                (
                    f'{{window="{window}",model="{model_label}"}}',
                    row.get("estimated_cost_cny", 0),
                )
            )
        family(
            f"fridgechef_ai_tokens_used_{window}",
            f"Current user's AI tokens used in the {window} window (persistent ledger).",
            "gauge",
            [("", status.get("used_tokens", 0))],
        )
        family(
            f"fridgechef_ai_tokens_limit_{window}",
            f"Current user's AI token limit for the {window} window (0 = unlimited).",
            "gauge",
            [("", status.get("limit_tokens", 0))],
        )
        family(
            f"fridgechef_ai_tokens_percent_used_{window}",
            f"Current user's AI token budget usage (0-100) for the {window} window.",
            "gauge",
            [("", status.get("percent_used", 0) or 0)],
        )
        family(
            f"fridgechef_ai_budget_warning_{window}",
            f"1 when the user's {window} token budget is >= 80% (or exhausted).",
            "gauge",
            [("", 1 if status.get("warning") else 0)],
        )
        family(
            f"fridgechef_ai_estimated_cost_cny_{window}",
            f"Rough estimated LLM cost in CNY for the user's {window} window (0 when prices unset).",
            "gauge",
            [("", status.get("estimated_cost_cny", 0))],
        )
    if model_token_samples:
        family(
            "fridgechef_ai_model_tokens_total",
            "Current user's AI tokens by model, window and kind (persistent ledger).",
            "gauge",
            model_token_samples,
        )
    if model_cost_samples:
        family(
            "fridgechef_ai_model_estimated_cost_cny",
            "Rough estimated LLM cost in CNY by model (0 when prices unset).",
            "gauge",
            model_cost_samples,
        )
    lines.append("")
    return "\n".join(lines)


metrics = Metrics()
