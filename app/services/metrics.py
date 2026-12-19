"""轻量进程内运行指标：请求延迟/状态、LLM 用量。多 worker 聚合需外层 Prometheus。"""

from __future__ import annotations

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
        self._max_samples = max_samples
        self._duration_samples: deque[float] = deque(maxlen=max_samples)
        self._requests_total = 0
        self._status_counts: Counter[str] = Counter()
        self._llm_calls = 0
        self._prompt_tokens = 0
        self._completion_tokens = 0
        self._cached_prompt_tokens = 0
        self._llm_models: Counter[str] = Counter()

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
            return {
                "uptime_seconds": round(time.monotonic() - self._started, 3),
                "requests": {
                    "total": self._requests_total,
                    "by_status": dict(self._status_counts),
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
                },
                "scope": "process-local",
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


metrics = Metrics()
