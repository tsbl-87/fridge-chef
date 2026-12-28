"""OpenAI 兼容 Chat Completions 客户端（T-18）：httpx 异步流式。"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import settings
from app.services.metrics import metrics

_shared_http_client: httpx.AsyncClient | None = None


def chat_stream_options(model: str | None) -> dict[str, str]:
    """聊天工具循环的模型选项。

    豆包 Pro 默认深度思考，普通聊天要经过多轮工具调用时延迟会很高；
    聊天链路使用 minimal（关闭思考、直接回答），复杂餐单仍由确定性规划器
    或明确工具结果承担；生成菜谱等质量敏感链路不传这个选项。
    其他模型不传这个参数，行为不变。
    """
    if str(model or "").lower().startswith("doubao-"):
        return {"reasoning_effort": "minimal"}
    return {}


def create_shared_http_client() -> httpx.AsyncClient:
    """应用级共享 AsyncClient：LLM / 视觉请求复用连接池（keep-alive）。"""
    return httpx.AsyncClient(
        timeout=httpx.Timeout(settings.http_pool_timeout_seconds, connect=10.0),
        limits=httpx.Limits(
            max_connections=max(1, settings.http_pool_max_connections),
            max_keepalive_connections=max(0, settings.http_pool_max_keepalive),
        ),
    )


def set_shared_http_client(client: httpx.AsyncClient | None) -> None:
    """lifespan 启动时注入共享 client，关闭时置回 None（测试也可注入）。"""
    global _shared_http_client
    _shared_http_client = client


def get_shared_http_client() -> httpx.AsyncClient | None:
    return _shared_http_client


class LLMError(RuntimeError):
    """大模型调用失败。"""


class LLMNotConfigured(LLMError):
    """没配 LLM_API_KEY。"""


class LLMAPIError(LLMError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass
class LLMStream:
    """异步文本增量流；遍历完可读 finish_reason / tool_calls。"""

    client: LLMClient
    payload: dict[str, Any]
    finish_reason: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, Any] | None = None
    # 深度思考模型会在 delta 里返回 reasoning_content；单独收集，不混入正文增量。
    reasoning_parts: list[str] = field(default_factory=list)
    _partial_tools: dict[int, dict[str, str]] = field(default_factory=dict, repr=False)

    async def __aiter__(self) -> AsyncIterator[str]:
        # 共享 client 不能带某个实例的 Authorization 默认头，所以逐请求带。
        async with self.client._client.stream(
            "POST",
            self.client.endpoint,
            json=self.payload,
            headers={"Authorization": f"Bearer {self.client.api_key}"},
            timeout=self.client.timeout,
        ) as response:
            if response.status_code >= 400:
                body = (await response.aread()).decode("utf-8", errors="replace")[:500]
                raise LLMAPIError(
                    f"大模型返回 HTTP {response.status_code}: {body}", response.status_code
                )

            async for line in response.aiter_lines():
                line = line.strip()
                if not line or not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if raw == "[DONE]":
                    # 不 break：让 aiter_lines 自然读到 EOF，httpx 才会把连接放回共享池复用。
                    continue
                try:
                    chunk = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if chunk.get("error"):
                    raise LLMAPIError(str(chunk["error"]))
                if isinstance(chunk.get("usage"), dict):
                    self.usage = chunk["usage"]
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                choice = choices[0]
                delta = choice.get("delta") or {}
                reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                if reasoning:
                    self.reasoning_parts.append(str(reasoning))
                content = delta.get("content")
                if content:
                    yield content
                for tc in delta.get("tool_calls") or []:
                    idx = int(tc.get("index", 0))
                    part = self._partial_tools.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if tc.get("id"):
                        part["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        part["name"] += fn["name"]
                    if fn.get("arguments"):
                        part["arguments"] += fn["arguments"]
                if choice.get("finish_reason"):
                    self.finish_reason = choice["finish_reason"]

            # 看到 [DONE] 会提前 break；把剩余字节读完，httpx 才会把连接放回共享池复用。
            if not response.is_stream_consumed:
                await response.aread()

        self.tool_calls = [
            ToolCall(id=p["id"], name=p["name"], arguments=p["arguments"])
            for _, p in sorted(self._partial_tools.items())
        ]
        if self.finish_reason is None:
            self.finish_reason = "tool_calls" if self.tool_calls else "stop"


class LLMClient:
    """OpenAI 兼容 /chat/completions；可换 base_url / model（DeepSeek、通义千问等）。"""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
        http_client: httpx.AsyncClient | None = None,
    ):
        self.base_url = (base_url or settings.llm_base_url).rstrip("/")
        self.api_key = api_key if api_key is not None else settings.llm_api_key
        self.model = model or settings.llm_model
        self.endpoint = f"{self.base_url}/chat/completions"
        self.timeout = timeout
        self.last_usage: dict[str, Any] | None = None
        # 显式 transport / http_client 的测试永远用自己的；否则用 lifespan 注入的共享池。
        if http_client is None and transport is None:
            http_client = get_shared_http_client()
        if http_client is not None:
            self._client = http_client
            self._owns_client = False
        else:
            self._client = httpx.AsyncClient(timeout=timeout, transport=transport)
            self._owns_client = True

    async def aclose(self) -> None:
        # 共享 client 归应用 lifespan 管；LLMClient 只关自己创建的。
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> LLMClient:
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.aclose()

    def stream_chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | None = None,
        **options: Any,
    ) -> LLMStream:
        if not self.api_key or self.api_key.strip() in {"sk-xxxx", "change-me"}:
            raise LLMNotConfigured("未配置 LLM_API_KEY")
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            **options,
        }
        if "stream_options" not in payload:
            payload["stream_options"] = {"include_usage": True}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice or "auto"
        return LLMStream(client=self, payload=payload)

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        **options: Any,
    ) -> str:
        """非流式调用便捷入口：把流式增量拼成完整文本。"""
        stream = self.stream_chat(messages, tools=tools, **options)
        text = "".join([delta async for delta in stream])
        self.last_usage = stream.usage
        metrics.record_llm_usage(self.model, stream.usage)
        return text
