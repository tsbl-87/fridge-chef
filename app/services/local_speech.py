"""服务器侧离线语音转写：Windows 优先 System.Speech，Linux 使用 sherpa-onnx。"""

from __future__ import annotations

import importlib
import logging
import os
import shutil
import subprocess
import threading
import wave
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

WINDOWS_ENGINE = "windows-speech-offline"
SHERPA_ENGINE = "sherpa-onnx-paraformer-offline"
DEFAULT_SHERPA_MODEL = "sherpa-onnx-paraformer-zh-small-2024-03-09"

_SHERPA_MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / DEFAULT_SHERPA_MODEL
_SHERPA_LOCK = threading.RLock()
_sherpa_recognizer_instance: Any | None = None
_sherpa_recognizer_dir = ""


class LocalSpeechError(RuntimeError):
    """服务器没有可用的离线语音引擎，或识别失败。"""


_PS1 = Path(__file__).with_name("transcribe_wav.ps1")


def _powershell() -> str | None:
    if os.name != "nt":
        return None
    return shutil.which("powershell") or shutil.which("pwsh")


def _windows_engine_ready() -> bool:
    return bool(_powershell() and _PS1.exists())


def _model_dir() -> Path:
    override = os.environ.get("VOICE_ASR_MODEL_DIR", "").strip()
    return Path(override).expanduser() if override else _SHERPA_MODEL_DIR


def _sherpa_ready() -> bool:
    model_dir = _model_dir()
    if not (model_dir / "model.int8.onnx").is_file() or not (model_dir / "tokens.txt").is_file():
        return False
    try:
        importlib.import_module("numpy")
        importlib.import_module("sherpa_onnx")
    except Exception:  # noqa: BLE001 - 可选依赖缺失时退回其他语音路径
        return False
    return True


def engine_name() -> str | None:
    """选择当前可用的离线引擎；VOICE_ASR_ENGINE 可强制 windows 或 sherpa。"""
    preference = os.environ.get("VOICE_ASR_ENGINE", "auto").strip().lower() or "auto"
    if preference == "windows":
        return WINDOWS_ENGINE if _windows_engine_ready() else None
    if preference in {"sherpa", "sherpa-onnx"}:
        return SHERPA_ENGINE if _sherpa_ready() else None
    if _windows_engine_ready():
        return WINDOWS_ENGINE
    if _sherpa_ready():
        return SHERPA_ENGINE
    return None


def available() -> bool:
    return engine_name() is not None


def _sherpa_threads() -> int:
    try:
        configured = int(os.environ.get("VOICE_ASR_THREADS", "2"))
    except ValueError:
        configured = 2
    return max(1, min(configured, os.cpu_count() or 1, 4))


def _sherpa_recognizer() -> Any:
    global _sherpa_recognizer_instance, _sherpa_recognizer_dir
    model_dir = _model_dir()
    with _SHERPA_LOCK:
        if _sherpa_recognizer_instance is not None and _sherpa_recognizer_dir == str(model_dir):
            return _sherpa_recognizer_instance
        model_path = model_dir / "model.int8.onnx"
        tokens_path = model_dir / "tokens.txt"
        if not model_path.is_file() or not tokens_path.is_file():
            raise LocalSpeechError("离线语音模型不存在，请先运行 scripts/download_asr_model.py")
        try:
            sherpa_onnx = importlib.import_module("sherpa_onnx")

            recognizer = sherpa_onnx.OfflineRecognizer.from_paraformer(
                paraformer=str(model_path),
                tokens=str(tokens_path),
                num_threads=_sherpa_threads(),
                sample_rate=16000,
                feature_dim=80,
                decoding_method="greedy_search",
            )
        except Exception as exc:  # noqa: BLE001 - 第三方库初始化失败统一转为语音错误
            logger.exception("初始化离线语音模型失败")
            raise LocalSpeechError("离线语音识别引擎初始化失败，请重试或用文字输入") from exc
        _sherpa_recognizer_instance = recognizer
        _sherpa_recognizer_dir = str(model_dir)
        return recognizer


def preload() -> None:
    """后台预热模型，避免服务启动后的第一次语音多等几秒。"""
    try:
        if engine_name() == SHERPA_ENGINE:
            _sherpa_recognizer()
    except Exception:  # noqa: BLE001 - 预热失败不影响服务，首次识别会再次尝试
        logger.warning("离线语音模型预热失败", exc_info=True)


def _read_pcm16_16k(audio_path: str | Path) -> Any:
    np = importlib.import_module("numpy")

    try:
        with wave.open(str(audio_path), "rb") as wav_file:
            if wav_file.getcomptype() != "NONE" or wav_file.getsampwidth() != 2:
                raise LocalSpeechError("只支持 16 位 PCM WAV 录音")
            channels = wav_file.getnchannels()
            sample_rate = wav_file.getframerate()
            frames = wav_file.readframes(wav_file.getnframes())
    except LocalSpeechError:
        raise
    except (wave.Error, EOFError, OSError) as exc:
        raise LocalSpeechError("录音文件无法读取，请重新录音") from exc
    if not frames:
        return np.zeros(0, dtype=np.float32)
    if sample_rate <= 0 or channels <= 0:
        raise LocalSpeechError("录音格式不支持，请重新录音")
    samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    if sample_rate != 16000:
        target_length = max(1, int(round(len(samples) * 16000 / sample_rate)))
        source_positions = np.linspace(0.0, len(samples) - 1, num=len(samples), dtype=np.float64)
        target_positions = np.linspace(0.0, len(samples) - 1, num=target_length, dtype=np.float64)
        samples = np.interp(target_positions, source_positions, samples).astype(np.float32)
    if samples.size:
        samples = samples - float(samples.mean())
        peak = float(np.abs(samples).max())
        if peak > 1e-4:
            active = np.where(np.abs(samples) > peak * 0.03)[0]
            if active.size:
                padding = 1600
                start = max(0, int(active[0]) - padding)
                end = min(len(samples), int(active[-1]) + padding + 1)
                samples = samples[start:end]
            peak = float(np.abs(samples).max()) if samples.size else 0.0
            if peak > 1e-4:
                samples = samples * (0.85 / peak)
    return samples


def _transcribe_sherpa(audio_path: str | Path) -> str:
    samples = _read_pcm16_16k(audio_path)
    if samples.size == 0:
        return ""
    try:
        with _SHERPA_LOCK:
            recognizer = _sherpa_recognizer()
            stream = recognizer.create_stream()
            stream.accept_waveform(16000, samples)
            recognizer.decode_stream(stream)
            text = str(stream.result.text or "")
    except LocalSpeechError:
        raise
    except Exception as exc:  # noqa: BLE001 - 识别库异常统一转为可重试错误
        logger.exception("离线语音识别失败")
        raise LocalSpeechError("离线语音识别失败，请重试或用文字输入") from exc
    return " ".join(text.split()).strip()


def _transcribe_windows(audio_path: str | Path, timeout: float) -> str:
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


def transcribe_wav(audio_path: str | Path, timeout: float = 25.0) -> str:
    """按当前引擎转写 16-bit PCM WAV。"""
    engine = engine_name()
    if engine == WINDOWS_ENGINE:
        return _transcribe_windows(audio_path, timeout)
    if engine == SHERPA_ENGINE:
        return _transcribe_sherpa(audio_path)
    raise LocalSpeechError("服务器上没有可用的语音识别引擎，请改用文字输入")
