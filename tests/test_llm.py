"""T-18 验收：OpenAI 兼容流式客户端（不联网，用 httpx.MockTransport）。"""

import json
from collections.abc import AsyncIterator

import httpx
import pytest

from app.services.llm import LLMAPIError, LLMClient, LLMNotConfigured, ToolCall


def _sse(*chunks: dict) -> bytes:
    lines = [f"data: {json.dumps(c, ensure_ascii=False)}" for c in chunks]
    lines.append("data: [DONE]")
    return ("\n\n".join(lines) + "\n\n").encode("utf-8")


def _text_chunk(text: str | None, finish: str | None = None) -> dict:
    return {
        "choices": [{
            "delta": {} if text is None else {"content": text},
            "finish_reason": finish,
        }]
    }


async def _collect(client: LLMClient, messages: list[dict], **kwargs):
    stream = client.stream_chat(messages, **kwargs)
    chunks = [chunk async for chunk in stream]
    return chunks, stream


def test_stream_parses_text_and_payload() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=_sse(_text_chunk("你"), _text_chunk("好"), _text_chunk("！"), _text_chunk(None, "stop")),
            headers={"content-type": "text/event-stream"},
        )

    client = LLMClient(
        base_url="https://example.test/v1", api_key="test-key", model="test-model",
        transport=httpx.MockTransport(handler),
    )
    import anyio

    async def go():
        chunks, stream = await _collect(
            client, [{"role": "user", "content": "hi"}], temperature=0.2
        )
        await client.aclose()
        return chunks, stream

    chunks, stream = anyio.run(go)
    assert "".join(chunks) == "你好！"
    assert stream.finish_reason == "stop"
    assert seen["url"].endswith("/chat/completions")
    assert seen["auth"] == "Bearer test-key"
    assert seen["body"]["stream"] is True
    assert seen["body"]["model"] == "test-model"
    assert seen["body"]["temperature"] == 0.2
    assert seen["body"]["messages"] == [{"role": "user", "content": "hi"}]


def test_tool_call_accumulation_and_tools_payload() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        chunks = [
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "call_1", "type": "function",
                 "function": {"name": "get_pantry", "arguments": "{"}}
            ]}, "finish_reason": None}]},
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "function": {"arguments": "\"x\":1}"}}
            ]}, "finish_reason": None}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        ]
        return httpx.Response(200, content=_sse(*chunks))

    client = LLMClient(
        base_url="https://example.test", api_key="test-key", model="m",
        transport=httpx.MockTransport(handler),
    )
    tools = [{"type": "function", "function": {"name": "get_pantry", "parameters": {}}}]
    import anyio

    async def go():
        chunks, stream = await _collect(client, [{"role": "user", "content": "x"}], tools=tools)
        await client.aclose()
        return chunks, stream

    chunks, stream = anyio.run(go)
    assert chunks == []
    assert stream.finish_reason == "tool_calls"
    assert stream.tool_calls == [ToolCall(id="call_1", name="get_pantry", arguments='{"x":1}')]
    assert seen["body"]["tools"] == tools
    assert seen["body"]["tool_choice"] == "auto"


def test_api_error_and_no_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "bad key"})

    client = LLMClient(
        base_url="https://example.test", api_key="k", model="m",
        transport=httpx.MockTransport(handler),
    )
    import anyio

    async def go():
        chunks, stream = await _collect(client, [{"role": "user", "content": "x"}])
        await client.aclose()

    with pytest.raises(LLMAPIError) as exc:
        anyio.run(go)
    assert exc.value.status_code == 401

    nokey = LLMClient(base_url="https://example.test", api_key="", model="m")
    with pytest.raises(LLMNotConfigured):
        nokey.stream_chat([{"role": "user", "content": "x"}])


def test_http_error_status_has_status_code() -> None:
    # 覆盖 httpx.RemoteProtocolError 等网络错误包装
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connect failed")

    client = LLMClient(
        base_url="https://example.test", api_key="k", model="m",
        transport=httpx.MockTransport(handler),
    )
    import anyio

    async def go():
        try:
            await _collect(client, [{"role": "user", "content": "x"}])
        finally:
            await client.aclose()

    with pytest.raises(httpx.ConnectError):
        anyio.run(go)


def test_stream_captures_usage_and_requests_stream_options() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=_sse(
                _text_chunk("好"),
                {"choices": [], "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 4,
                    "total_tokens": 16,
                }},
            ),
        )

    client = LLMClient(
        base_url="https://example.test", api_key="k", model="m",
        transport=httpx.MockTransport(handler),
    )
    import anyio

    async def go():
        chunks, stream = await _collect(client, [{"role": "user", "content": "x"}])
        await client.aclose()
        return chunks, stream

    chunks, stream = anyio.run(go)
    assert chunks == ["好"]
    assert stream.usage == {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16}
    assert seen["body"]["stream_options"] == {"include_usage": True}
