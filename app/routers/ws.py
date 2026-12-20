"""T-171 WebSocket 语音对话：文本/音频 WAV 进 → 菜谱检索回答 → 客户端朗读文本。

鉴权：`/ws/voice?token=<access_token>`（短时 access token）。
不支持服务器 TTS；客户端收到 reply 后自行用 speechSynthesis 朗读。
"""

from __future__ import annotations

import base64
import binascii
import tempfile
from fnmatch import fnmatch
from pathlib import Path
from urllib.parse import urlparse

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import or_
from sqlmodel import Session, col, select
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import engine
from app.models import Recipe, RevokedToken, User
from app.security import decode_access_token
from app.services import local_speech
from app.services.auth_cookies import ACCESS_COOKIE
from app.services.recipe_rag import answer_recipe_question

router = APIRouter(tags=["voice-ws"])

MAX_AUDIO_BYTES = 5 * 1024 * 1024


def _origin_allowed(origin: str | None) -> bool:
    """浏览器 Cookie 鉴权时校验 Origin；无 Origin 的非浏览器客户端不受影响。"""
    if not origin:
        return True
    try:
        hostname = (urlparse(origin).hostname or "").strip("[]").lower()
    except ValueError:
        return False
    hosts = [item.strip().strip("[]").lower() for item in settings.trusted_hosts.split(",") if item.strip()]
    return bool(hostname) and any(fnmatch(hostname, allowed) for allowed in hosts)


def _user_from_token(token: str) -> User | None:
    if not token:
        return None
    try:
        payload = decode_access_token(token)
        user_id = int(payload.get("sub", ""))
        jti = str(payload.get("jti") or "")
    except (jwt.InvalidTokenError, TypeError, ValueError):
        return None
    with Session(engine) as session:
        if not jti or session.get(RevokedToken, jti) is not None:
            return None
        user = session.get(User, user_id)
        if user is None or int(payload.get("ver", 0) or 0) != int(user.token_version or 0):
            return None
        return user


def _answer_for_user(question: str, user_id: int) -> dict:
    with Session(engine) as session:
        recipes = list(
            session.exec(
                select(Recipe).where(
                    or_(col(Recipe.owner_id).is_(None), col(Recipe.owner_id) == user_id)
                )
            ).all()
        )
    return answer_recipe_question(question, recipes, top_k=3)


async def _transcribe_audio(audio_base64: str, mime_type: str = "audio/wav") -> str:
    if mime_type.lower() not in {"audio/wav", "audio/x-wav", "audio/wave"}:
        raise ValueError("只支持 WAV 录音")
    try:
        data = base64.b64decode(audio_base64.strip(), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("录音数据格式不对") from exc
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("只支持 WAV 录音")
    if len(data) > MAX_AUDIO_BYTES:
        raise ValueError("录音太长了，请说短一点")
    if not local_speech.available():
        raise RuntimeError("这台电脑没有可用的本地语音识别引擎")
    temporary = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    path = Path(temporary.name)
    try:
        temporary.write(data)
        temporary.close()
        return await run_in_threadpool(local_speech.transcribe_wav, path)
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


@router.websocket("/ws/voice")
async def voice_ws(websocket: WebSocket) -> None:
    await websocket.accept()
    token = websocket.query_params.get("token", "")
    user = _user_from_token(token) if token else None
    if user is None and not token and settings.auth_cookie_enabled:
        origin = websocket.headers.get("origin")
        if _origin_allowed(origin):
            user = _user_from_token(websocket.cookies.get(ACCESS_COOKIE, ""))
    if user is None:
        await websocket.send_json(
            {"type": "error", "code": "unauthorized", "message": "未登录或 token 无效"}
        )
        await websocket.close(code=4401)
        return
    user_id = user.id or 0
    try:
        while True:
            try:
                message = await websocket.receive_json()
            except ValueError:
                await websocket.send_json(
                    {"type": "error", "code": "bad_json", "message": "消息需要是 JSON 对象"}
                )
                continue
            if not isinstance(message, dict):
                await websocket.send_json({"type": "error", "message": "消息需要是 JSON 对象"})
                continue
            kind = message.get("type")
            if kind == "ping":
                await websocket.send_json({"type": "pong"})
                continue
            if kind == "text":
                text = str(message.get("text") or "").strip()
                if not text:
                    await websocket.send_json({"type": "error", "message": "请先输入问题"})
                    continue
                await websocket.send_json({"type": "transcript", "text": text})
                reply = _answer_for_user(text, user_id)
                await websocket.send_json({"type": "reply", **reply})
                continue
            if kind == "audio":
                try:
                    transcript = await _transcribe_audio(
                        str(message.get("audio_base64") or ""),
                        str(message.get("mime_type") or "audio/wav"),
                    )
                except RuntimeError as exc:
                    await websocket.send_json(
                        {"type": "error", "code": "speech_unavailable", "message": str(exc)}
                    )
                    continue
                except ValueError as exc:
                    await websocket.send_json({"type": "error", "message": str(exc)})
                    continue
                await websocket.send_json({"type": "transcript", "text": transcript})
                reply = _answer_for_user(transcript, user_id)
                await websocket.send_json({"type": "reply", **reply})
                continue
            await websocket.send_json(
                {"type": "error", "message": "type 只支持 text / audio / ping"}
            )
    except WebSocketDisconnect:
        return
