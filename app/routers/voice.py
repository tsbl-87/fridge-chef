"""本地离线语音输入接口：浏览器录音 → 本机 Windows 离线转写。"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.deps import get_current_user
from app.models import User
from app.services import local_speech
from app.services.rate_limit import enforce_rate_limit_async

router = APIRouter(prefix="/api/voice", tags=["voice"])

MAX_AUDIO_BYTES = 5 * 1024 * 1024


class VoiceTextRequest(BaseModel):
    text: str = Field(min_length=1, max_length=800)


@router.get("/status", summary="当前语音识别后端能力")
async def voice_status(
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """前端据此决定用服务器离线引擎，还是回退到浏览器语音识别。"""
    del current_user
    available = bool(local_speech.available())
    return {
        "server_available": available,
        "engine": "windows-speech-offline" if available else None,
        "browser_fallback": True,
        "browser_fallback_online": True,
    }


@router.post("/ask", summary="语音转写后的短问答（不写入聊天记录）")
async def voice_ask(
    payload: VoiceTextRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """浏览器语音识别兜底后经 HTTP 回答；线上代理的 WebSocket 不转发 Cookie 时仍可用。"""
    user_id = int(current_user.id or 0)
    await enforce_rate_limit_async(
        "voice-ask",
        user_id,
        limit=settings.ai_rate_limit_per_minute,
        window_seconds=60,
    )
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="请先说一句问题")
    from app.routers.ws import _answer_for_user

    reply = await run_in_threadpool(_answer_for_user, text, user_id)
    return {"transcript": text, **reply}


@router.post("/transcribe", summary="本地离线语音转文字（WAV）")
async def transcribe(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    await enforce_rate_limit_async(
        "voice-transcribe",
        current_user.id or 0,
        limit=settings.ai_rate_limit_per_minute,
        window_seconds=60,
    )
    del current_user
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="没有收到录音")
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="录音太长了，请说短一点")
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise HTTPException(status_code=400, detail="只支持 WAV 录音")
    if not local_speech.available():
        raise HTTPException(status_code=503, detail="这台电脑没有可用的本地语音识别引擎")

    temporary = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    path = Path(temporary.name)
    try:
        temporary.write(data)
        temporary.close()
        text = await run_in_threadpool(local_speech.transcribe_wav, path)
    except local_speech.LocalSpeechError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    return {"text": text, "language": "zh-CN", "engine": "windows-speech-offline"}
