"""本地离线语音输入接口：浏览器录音 → 本机 Windows 离线转写。"""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.deps import get_current_user
from app.models import User
from app.services.rate_limit import enforce_rate_limit_async
from app.services import local_speech

router = APIRouter(prefix="/api/voice", tags=["voice"])

MAX_AUDIO_BYTES = 5 * 1024 * 1024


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
