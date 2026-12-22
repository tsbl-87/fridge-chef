"""CVE-2026-137940（Pillow <=13.0.0 ImageMath DIV_I/MOD_I）的可达性缓解证据。

上游暂无修复版；应用不调用 ImageMath，格式白名单也排除可构造 mode-I 的 TIFF。
这些测试是回归护栏，不冒称补丁或零风险。
"""

from __future__ import annotations

import ast
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import HTTPException
from PIL import Image, ImageMath

from app.routers import vision as vision_router

ROOT = Path(__file__).resolve().parents[1]


def _encoded(image: Image.Image, fmt: str) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def test_app_source_does_not_reference_image_math() -> None:
    hits: list[str] = []
    for path in sorted((ROOT / "app").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "ImageMath":
                hits.append(str(path))
            elif isinstance(node, ast.Attribute) and node.attr == "ImageMath":
                hits.append(str(path))
            elif isinstance(node, ast.Import) and any("ImageMath" in alias.name for alias in node.names):
                hits.append(str(path))
            elif isinstance(node, ast.ImportFrom) and any(alias.name == "ImageMath" for alias in node.names):
                hits.append(str(path))
    assert hits == []


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_sanitize_never_calls_imagemath_for_allowed_formats(fmt, monkeypatch) -> None:
    called: list[str] = []

    def trap(*_args, **_kwargs):
        called.append("imagemath")
        raise AssertionError("ImageMath must not be reachable from image upload sanitization")

    for name in ("eval", "lambda_eval"):
        if hasattr(ImageMath, name):
            monkeypatch.setattr(ImageMath, name, trap)
    clean, mime = vision_router._sanitize_image(_encoded(Image.new("RGB", (32, 32), "red"), fmt), "image/jpeg")
    assert mime == "image/jpeg" and clean.startswith(b"\xff\xd8") and called == []


def test_sanitize_rejects_tiff_even_with_an_image_content_type() -> None:
    raw = _encoded(Image.new("RGB", (32, 32), "red"), "TIFF")
    with pytest.raises(HTTPException) as caught:
        vision_router._sanitize_image(raw, "image/jpeg")
    assert caught.value.status_code == 415


def test_sanitize_rejects_more_than_24_million_pixels_and_tiny_images() -> None:
    # 6001 x 4000 = 24,004,000 > 上限；(L) 单通道仅约 24 MB，生成一次用于真实尺寸检查。
    oversized = _encoded(Image.new("L", (6001, 4000), 0), "PNG")
    with pytest.raises(HTTPException) as caught:
        vision_router._sanitize_image(oversized, "image/png")
    assert caught.value.status_code == 413 and "像素过大" in caught.value.detail

    tiny = _encoded(Image.new("RGB", (15, 15), "red"), "PNG")
    with pytest.raises(HTTPException) as too_small:
        vision_router._sanitize_image(tiny, "image/png")
    assert too_small.value.status_code == 400 and "太小" in too_small.value.detail
