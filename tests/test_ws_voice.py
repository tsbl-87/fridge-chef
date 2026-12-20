"""T-171 WebSocket 语音对话：鉴权、text/audio 消息、检索回答、错误路径。"""

from __future__ import annotations

import base64
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

import app.routers.ws as ws_module
from app.config import settings
from app.database import get_session
from app.main import app
from app.models import Recipe
from app.services import local_speech

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def api(monkeypatch) -> Generator:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    monkeypatch.setattr(ws_module, "engine", engine)
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str) -> tuple[str, int]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    return response.json()["access_token"], int(response.json()["user"]["id"])


def test_voice_ws_unauthorized_closes(api) -> None:
    client, _engine = api
    with client.websocket_connect("/ws/voice") as websocket:
        message = websocket.receive_json()
        assert message["type"] == "error" and message["code"] == "unauthorized"


def test_voice_ws_cookie_auth_and_origin_guard(api, monkeypatch) -> None:
    client, _engine = api
    monkeypatch.setattr(settings, "auth_cookie_enabled", True)
    response = client.post(
        "/api/auth/register", json={"username": "语音Cookie", "password": "secret123"}
    )
    assert response.status_code == 201
    login = client.post(
        "/api/auth/login", json={"username": "语音Cookie", "password": "secret123"}
    )
    assert login.status_code == 200
    access_cookie = login.cookies.get("fridgechef_access")
    assert access_cookie

    with client.websocket_connect(
        "/ws/voice",
        headers={"origin": "http://testserver", "cookie": "fridgechef_access=" + access_cookie},
    ) as websocket:
        websocket.send_json({"type": "ping"})
        assert websocket.receive_json() == {"type": "pong"}

    with client.websocket_connect(
        "/ws/voice",
        headers={"origin": "https://evil.example", "cookie": "fridgechef_access=" + access_cookie},
    ) as websocket:
        message = websocket.receive_json()
        assert message["type"] == "error" and message["code"] == "unauthorized"


def test_voice_ws_query_token_rejects_cross_origin_browser(api) -> None:
    client, _engine = api
    token, _user_id = _register(client, "跨源令牌")
    with client.websocket_connect(
        "/ws/voice?token=" + token, headers={"origin": "https://evil.example"}
    ) as websocket:
        message = websocket.receive_json()
        assert message["type"] == "error" and message["code"] == "unauthorized"


def test_voice_ws_text_and_audio_messages(api, monkeypatch) -> None:
    client, engine = api
    token, user_id = _register(client, "语音用户")
    with Session(engine) as session:
        session.add(
            Recipe(
                title="番茄炒蛋",
                steps=["番茄切块", "先炒鸡蛋", "合炒"],
                ingredients=[{"name": "番茄"}, {"name": "鸡蛋"}],
                owner_id=user_id,
            )
        )
        session.commit()

    wav = (ROOT / "docs" / "demo" / "sample-voice.wav").read_bytes()
    wav_b64 = base64.b64encode(wav).decode("ascii")
    with client.websocket_connect("/ws/voice?token=" + token) as websocket:
        websocket.send_json({"type": "ping"})
        assert websocket.receive_json() == {"type": "pong"}

        websocket.send_json({"type": "text", "text": "番茄炒蛋怎么做"})
        assert websocket.receive_json() == {"type": "transcript", "text": "番茄炒蛋怎么做"}
        reply = websocket.receive_json()
        assert reply["type"] == "reply" and reply["matched"] is True
        assert reply["sources"][0]["title"] == "番茄炒蛋"
        assert "番茄切块" in reply["answer"]

        websocket.send_text("not-json")
        bad = websocket.receive_json()
        assert bad["type"] == "error" and bad["code"] == "bad_json"

        monkeypatch.setattr(local_speech, "available", lambda: False)
        websocket.send_json({"type": "audio", "audio_base64": wav_b64, "mime_type": "audio/wav"})
        unavailable = websocket.receive_json()
        assert unavailable["type"] == "error" and unavailable["code"] == "speech_unavailable"

        monkeypatch.setattr(local_speech, "available", lambda: True)
        monkeypatch.setattr(local_speech, "transcribe_wav", lambda path: "番茄炒蛋怎么做")
        websocket.send_json({"type": "audio", "audio_base64": wav_b64, "mime_type": "audio/wav"})
        assert websocket.receive_json() == {"type": "transcript", "text": "番茄炒蛋怎么做"}
        audio_reply = websocket.receive_json()
        assert audio_reply["type"] == "reply" and audio_reply["matched"] is True

        websocket.send_json({"type": "audio", "audio_base64": "AAAA"})
        assert websocket.receive_json()["type"] == "error"
