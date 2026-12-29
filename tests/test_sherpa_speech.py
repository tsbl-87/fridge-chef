"""sherpa-onnx 服务器离线中文转写；只有安装模型的环境才执行。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services import local_speech

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "voice_zh.wav"

pytestmark = pytest.mark.skipif(
    local_speech.engine_name() != local_speech.SHERPA_ENGINE,
    reason="当前环境没有 sherpa-onnx 中文模型（或强制使用其他引擎）",
)


def test_sherpa_transcribes_voice_fixture_offline() -> None:
    text = local_speech.transcribe_wav(FIXTURE)
    assert "今天" in text
    assert "什么" in text
