"""本地离线语音输入：Windows System.Speech 转写 + 登录后的 WAV 接口。"""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel

from app.database import get_session
from app.main import app
from app.services import local_speech

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "voice_zh.wav"


@pytest.fixture()
def client_ctx():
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
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.mark.skipif(not local_speech.available(), reason="仅 Windows 有本机 System.Speech")
def test_local_speech_engine_transcribes_offline() -> None:
    text = local_speech.transcribe_wav(FIXTURE)
    assert "今天" in text
    assert "什么" in text


@pytest.mark.skipif(not local_speech.available(), reason="仅 Windows 有本机 System.Speech")
def test_transcribe_endpoint_requires_login_and_returns_text(client_ctx) -> None:
    client = client_ctx
    payload = FIXTURE.read_bytes()
    assert client.post(
        "/api/voice/transcribe",
        content=payload,
        headers={"Content-Type": "audio/wav"},
    ).status_code == 401

    registered = client.post(
        "/api/auth/register", json={"username": "离线语音", "password": "secret123"}
    )
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
    response = client.post(
        "/api/voice/transcribe",
        headers=headers,
        content=payload,
    )
    assert response.status_code == 200
    data = response.json()
    assert "今天" in data["text"]
    assert data["engine"] == "windows-speech-offline"

    bad = client.post(
        "/api/voice/transcribe",
        headers=headers,
        content=b"not a wav",
    )
    assert bad.status_code == 400
