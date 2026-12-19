"""T-170 演示样例资产：PNG/WAV 文件存在、格式头正确（合成样例，不验证识别准确率）。"""

from __future__ import annotations

import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_demo_assets_have_expected_formats() -> None:
    png = (ROOT / "docs" / "demo" / "sample-meal.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", png[16:24])
    assert (width, height) == (320, 240)

    wav = (ROOT / "docs" / "demo" / "sample-voice.wav").read_bytes()
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"
    assert len(wav) > 44
