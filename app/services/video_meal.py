"""短视频整餐识别：ffmpeg 抽 3-5 个关键帧、感知哈希去重，再用视觉模型估算并汇总。"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.services import vision

MAX_VIDEO_SECONDS = 10.5
MAX_KEYFRAMES = 5
VIDEO_VISION_BUDGET_SECONDS = 120.0
MAX_VIDEO_PIXELS = 3840 * 2160
VIDEO_NOTICE = "没从视频里认出食物，请重拍或手动记一餐。"
VIDEO_DISCLAIMER = "AI 视频粗估（误差未校准），仅供参考；关键帧去重后汇总，不代表精确营养检测。"


class VideoMealError(ValueError):
    """视频校验 / 抽帧失败时给用户看的原因。"""


def _binary(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise VideoMealError("本机缺少 ffmpeg / ffprobe，暂时不能识别短视频；请手动记一餐。")
    return found


def _probe_duration(path: Path) -> float:
    ffprobe = _binary("ffprobe")
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=20, check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise VideoMealError("读取视频信息超时或失败，请换一个更短的视频。") from exc
    if proc.returncode != 0:
        raise VideoMealError("无法读取这个视频，请换一个 10 秒以内的 MP4 / WebM / MOV 文件。")
    try:
        return float((proc.stdout or "").strip())
    except ValueError as exc:
        raise VideoMealError("无法读取视频时长，请换一个视频文件。") from exc


def _check_video_size(path: Path) -> None:
    ffprobe = _binary("ffprobe")
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=20, check=False,
        )
        data = json.loads(proc.stdout or "{}") if proc.returncode == 0 else {}
        streams = data.get("streams") or []
        if not streams:
            raise VideoMealError("没有找到可用的视频画面，请换一个视频。")
        width = int(streams[0].get("width") or 0)
        height = int(streams[0].get("height") or 0)
        if width * height > MAX_VIDEO_PIXELS:
            raise VideoMealError("视频分辨率过高，请压缩到 1080p 或更低后再试。")
    except VideoMealError:
        raise
    except (subprocess.TimeoutExpired, OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise VideoMealError("视频格式无法解析，请换一个短视频。") from exc


def _average_hash(path: Path) -> int:
    """用 ffmpeg 缩成 8×8 灰度图，计算 64 位均值哈希；不依赖 Pillow。"""
    ffmpeg = _binary("ffmpeg")
    try:
        proc = subprocess.run(
            [ffmpeg, "-nostdin", "-threads", "1", "-v", "error", "-i", str(path), "-vf", "scale=8:8,format=gray",
             "-frames:v", "1", "-f", "rawvideo", "pipe:1"],
            capture_output=True, timeout=20, check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return 0
    data = proc.stdout
    if proc.returncode != 0 or len(data) < 64:
        return 0
    pixels = list(data[:64])
    avg = sum(pixels) / 64.0
    bits = 0
    for i, value in enumerate(pixels):
        if value >= avg:
            bits |= 1 << i
    return bits


def _hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def extract_keyframes(video_bytes: bytes, filename: str = "meal.mp4") -> dict[str, Any]:
    """同步函数（由路由放线程池）：返回去重后的 JPEG 帧、时间点与统计。"""
    ffmpeg = _binary("ffmpeg")
    suffix = Path(filename or "meal.mp4").suffix.lower() or ".mp4"
    if suffix not in {".mp4", ".webm", ".mov", ".mkv", ".m4v"}:
        suffix = ".mp4"
    with tempfile.TemporaryDirectory(prefix="fc-video-") as tmp:
        temp = Path(tmp)
        source = temp / f"input{suffix}"
        source.write_bytes(video_bytes)
        duration = _probe_duration(source)
        if duration <= 0.2:
            raise VideoMealError("视频太短了，请上传 1-10 秒的用餐短视频。")
        if duration > MAX_VIDEO_SECONDS:
            raise VideoMealError(f"视频超过 10 秒（当前 {duration:.1f} 秒），请剪短到 10 秒以内再试。")
        _check_video_size(source)
        frames: list[bytes] = []
        timestamps: list[float] = []
        hashes: list[int] = []
        extracted = 0
        duplicates = 0
        for index in range(MAX_KEYFRAMES):
            moment = duration * (index + 0.5) / MAX_KEYFRAMES
            frame_path = temp / f"frame_{index}.jpg"
            try:
                proc = subprocess.run(
                    [ffmpeg, "-nostdin", "-threads", "1", "-v", "error", "-ss", f"{moment:.3f}", "-i", str(source),
                     "-frames:v", "1", "-vf", "scale='min(1600,iw)':-2", "-q:v", "3", "-y", str(frame_path)],
                    capture_output=True, timeout=30, check=False,
                )
            except (subprocess.TimeoutExpired, OSError):
                continue
            if proc.returncode != 0 or not frame_path.exists():
                continue
            data = frame_path.read_bytes()
            if len(data) < 100:
                continue
            extracted += 1
            fingerprint = _average_hash(frame_path)
            if fingerprint and any(_hamming(fingerprint, old) <= 3 for old in hashes):
                duplicates += 1
                continue
            if fingerprint:
                hashes.append(fingerprint)
            frames.append(data)
            timestamps.append(round(moment, 2))
        if not frames:
            raise VideoMealError("没能从视频里提取画面，请换一个视频文件。")
        return {
            "frames": frames,
            "timestamps": timestamps,
            "duration_seconds": round(duration, 2),
            "extracted_count": extracted,
            "kept_count": len(frames),
            "duplicates_removed": duplicates,
        }


async def process_video_meal(
    video_bytes: bytes,
    filename: str,
    *,
    on_usage: Callable[[str, dict[str, Any] | None], None] | None = None,
) -> dict[str, Any]:
    """抽帧去重 → 每帧估算 → 同名菜品平均、不同菜品求和。失败帧跳过。"""
    extraction = await run_in_threadpool(extract_keyframes, video_bytes, filename)
    items: list[dict[str, Any]] = []
    frames_used = 0
    deadline = time.monotonic() + VIDEO_VISION_BUDGET_SECONDS
    for frame in extraction["frames"]:
        remaining = deadline - time.monotonic()
        if remaining <= 0.5:
            break
        try:
            estimate = await asyncio.wait_for(
                vision.estimate_meal_from_image(frame, "image/jpeg", on_usage=on_usage),
                timeout=min(float(settings.vision_timeout_seconds), remaining),
            )
        except TimeoutError:
            continue
        if estimate is None or not estimate.is_food or not estimate.dish_name.strip():
            continue
        frames_used += 1
        items.append({
            "dish_name": estimate.dish_name.strip(),
            "portion": estimate.portion,
            "calories_kcal": float(estimate.calories_kcal),
            "protein_g": float(estimate.protein_g),
            "carbs_g": float(estimate.carbs_g or 0),
            "fat_g": float(estimate.fat_g or 0),
            "confidence": estimate.confidence,
        })
    meta = {
        "duration_seconds": extraction["duration_seconds"],
        "extracted_count": extraction["extracted_count"],
        "kept_count": extraction["kept_count"],
        "duplicates_removed": extraction["duplicates_removed"],
        "frames_analyzed": frames_used,
        "timestamps": extraction["timestamps"],
        "partial": frames_used < extraction["kept_count"],
    }
    if not items:
        return {"recognized": False, "notice": VIDEO_NOTICE, "disclaimer": VIDEO_DISCLAIMER, "keyframes": meta, "dishes": [], "totals": {}}

    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        grouped.setdefault(item["dish_name"], []).append(item)
    dishes: list[dict[str, Any]] = []
    totals = {"calories_kcal": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0}
    for name, rows in grouped.items():
        count = len(rows)
        avg = {
            "calories_kcal": round(sum(r["calories_kcal"] for r in rows) / count, 1),
            "protein_g": round(sum(r["protein_g"] for r in rows) / count, 1),
            "carbs_g": round(sum(r["carbs_g"] for r in rows) / count, 1),
            "fat_g": round(sum(r["fat_g"] for r in rows) / count, 1),
        }
        dishes.append({
            "dish_name": name,
            "portion": rows[0]["portion"],
            "seen_frames": count,
            "confidence": rows[0]["confidence"],
            **avg,
        })
        for key in totals:
            totals[key] += avg[key]
    return {
        "recognized": True,
        "notice": "",
        "disclaimer": VIDEO_DISCLAIMER,
        "keyframes": meta,
        "partial": meta["partial"],
        "dishes": dishes,
        "totals": {key: round(value, 1) for key, value in totals.items()},
        "dish_name": "视频整餐：" + "、".join(item["dish_name"] for item in dishes),
    }
