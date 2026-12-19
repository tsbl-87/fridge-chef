"""T-170 生成演示用样例资产（合成图 / 合成音，仅格式演示，不是真实餐盘照/录音）。"""

from __future__ import annotations

import math
import struct
import wave
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "docs" / "demo"


def _png(width: int, height: int, rows: list[bytes]) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + row for row in rows)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def make_meal_png() -> bytes:
    width, height = 320, 240
    rows: list[bytes] = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            # 桌布
            r, g, b = 238, 232, 213
            # 盘子的椭圆
            if ((x - 160) / 115) ** 2 + ((y - 122) / 96) ** 2 <= 1:
                r, g, b = 250, 248, 242
            if ((x - 160) / 97) ** 2 + ((y - 122) / 80) ** 2 <= 1:
                r, g, b = 255, 255, 252
            # 番茄块（橙红）
            if (x - 125) ** 2 + (y - 110) ** 2 <= 38 ** 2:
                r, g, b = 214, 77, 50
            # 炒蛋（金黄）
            if (x - 195) ** 2 + (y - 125) ** 2 <= 42 ** 2:
                r, g, b = 242, 191, 62
            # 葱花（绿色小点）
            if (x - 160) ** 2 + (y - 158) ** 2 <= 10 ** 2:
                r, g, b = 63, 128, 74
            row.extend((r, g, b))
        rows.append(bytes(row))
    return _png(width, height, rows)


def make_voice_wav() -> bytes:
    path = OUT / "sample-voice.wav"
    sample_rate = 16000
    duration = 1.0
    frames = int(sample_rate * duration)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        data = bytearray()
        for i in range(frames):
            value = int(0.2 * 32767 * math.sin(2 * math.pi * 440 * i / sample_rate))
            data.extend(struct.pack("<h", value))
        handle.writeframes(bytes(data))
    return path.read_bytes()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "sample-meal.png").write_bytes(make_meal_png())
    wav = make_voice_wav()
    print(f"sample-meal.png { (OUT / 'sample-meal.png').stat().st_size } bytes")
    print(f"sample-voice.wav {len(wav)} bytes")


if __name__ == "__main__":
    main()
