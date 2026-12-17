"""本机离线语音转写：Windows 自带的 System.Speech，不调用任何在线识别接口。"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


class LocalSpeechError(RuntimeError):
    """本机没有可用的离线语音引擎，或识别失败。"""


_PS1 = Path(__file__).with_name("transcribe_wav.ps1")


def _powershell() -> str | None:
    if os.name != "nt":
        return None
    return shutil.which("powershell") or shutil.which("pwsh")


def available() -> bool:
    return bool(_powershell() and _PS1.exists())


def transcribe_wav(audio_path: str | Path, timeout: float = 25.0) -> str:
    """使用本机 Windows 离线听写引擎转写 16-bit PCM WAV。"""
    exe = _powershell()
    if not exe or not _PS1.exists():
        raise LocalSpeechError("这台电脑没有可用的本地语音识别引擎")
    try:
        result = subprocess.run(
            [
                exe,
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(_PS1),
                "-AudioPath",
                str(audio_path),
                "-Culture",
                "zh-CN",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise LocalSpeechError("本地语音识别暂时不可用") from exc
    if result.returncode != 0:
        raise LocalSpeechError("本地语音识别失败，请重试或用文字输入")
    text = " ".join(
        line.strip()
        for line in result.stdout.splitlines()
        if line.strip() and line.strip() != "__NO_SPEECH__"
    ).strip()
    return text
