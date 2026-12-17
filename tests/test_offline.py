"""完全离线运行：运行时外部 LLM / 联网搜索被禁用，不能发外网请求。"""

import anyio
import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel

from app.models import User
from app.services import agent as agent_module
from app.services import web as web_service
from app.services.agent import fallback_chat, run_agent
from app.services.llm import LLMClient, LLMNotConfigured


def _session_user() -> tuple[Session, User]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    user = User(
        username="离线用户",
        password_hash="x",
        sex="male",
        age=25,
        height_cm=175,
        weight_kg=70,
        activity_level="moderate",
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return session, user


def test_llm_runtime_blocks_real_network() -> None:
    client = LLMClient(base_url="https://example.test", api_key="real-looking-key", model="m")
    with pytest.raises(LLMNotConfigured, match="离线"):
        client.stream_chat([{"role": "user", "content": "hi"}])
    anyio.run(client.aclose)


def test_web_search_and_fetch_block_without_test_client(monkeypatch) -> None:
    def explode(*_args, **_kwargs):
        raise AssertionError("离线模式下不应创建 HTTP 客户端或解析域名")

    monkeypatch.setattr(web_service.httpx, "Client", explode)
    monkeypatch.setattr(web_service.socket, "getaddrinfo", explode)
    with pytest.raises(web_service.WebError, match="离线"):
        web_service.search_web("番茄炒蛋 热量")
    with pytest.raises(web_service.WebError, match="离线"):
        web_service.fetch_webpage("https://example.com/recipe")


def test_fallback_does_not_search_online_and_uses_local_rule(monkeypatch) -> None:
    session, user = _session_user()
    try:
        def explode(*_args, **_kwargs):
            raise AssertionError("自动兜底不能发起联网搜索")

        monkeypatch.setattr(web_service.httpx, "Client", explode)
        result = fallback_chat("红烧狮子头怎么做", current_user=user, session=session)
        assert result["engine"] == "rule"
        assert "离线" in result["text"]
        assert "本地" in result["text"]
    finally:
        session.close()


def test_run_agent_without_client_falls_back_offline(monkeypatch) -> None:
    session, user = _session_user()
    try:
        async def collect():
            return [
                event
                async for event in run_agent(
                    "今天吃什么", current_user=user, session=session
                )
            ]

        events = anyio.run(collect)
        assert events[-1]["finish_reason"] == "fallback"
        assert events[-1]["engine"] == "rule"
        assert "离线" in events[-1].get("error", "")
        assert "本地规则" in "".join(event.get("text", "") for event in events)
    finally:
        session.close()


def test_static_pages_do_not_load_remote_assets() -> None:
    from pathlib import Path

    static = Path(__file__).resolve().parents[1] / "app" / "static"
    for page in ("chat.html", "profile.html", "recipe.html", "settings.html"):
        html = (static / page).read_text(encoding="utf-8")
        assert 'src="http' not in html
        assert 'src="//' not in html
        assert 'href="http' not in html
        assert 'href="//' not in html
        assert "cdn.jsdelivr.net" not in html


def test_local_launcher_files_exist_and_loopback_only() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    launcher = (root / "run_local.py").read_text(encoding="utf-8")
    batch_bytes = (root / "start_local.bat").read_bytes()
    batch = batch_bytes.decode("ascii")
    assert 'host="127.0.0.1"' in launcher
    assert "127.0.0.1" in launcher
    assert "run_local.py" in batch
    # cmd.exe 对 LF-only / 无 BOM 的 UTF-8 批处理会解析错（曾导致双击启动失败）
    assert batch_bytes.count(b"\r\n") == batch_bytes.count(b"\n")
    assert all(byte < 128 for byte in batch_bytes)
