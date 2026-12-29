"""所有图片上传入口都应显示所选图片预览（本地静态契约）。"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_chat_displays_uploaded_image_in_user_message() -> None:
    script = client.get("/static/chat.js").text
    styles = client.get("/static/chat.css").text
    assert 'className = "message-image"' in script
    assert 'preview.alt = "选择的图片："' in script
    assert ".message-image" in styles
    assert "object-fit: cover" in styles


def test_chat_image_picker_supports_multiple_selection_and_selection_wording() -> None:
    html = client.get("/ui").text
    tag = re.search(r'<input[^>]*id="imageInput"[^>]*>', html)
    assert tag is not None
    assert "multiple" in tag.group(0)
    assert 'title="图片选择（可多选）"' in html
    assert "发送图片" not in html
    script = client.get("/static/chat.js").text
    assert "Array.from(imageInput.files)" in script
    assert "选择了一张图片" in script
    assert "for (const file of files)" in script
    assert "await processImageFile(file)" in script


def test_health_plate_photo_previews_selection() -> None:
    html = client.get("/ui/health").text
    script = client.get("/static/photo-meal.js").text
    assert 'id="photoPreview"' in html
    assert 'id="photoPreviewImg"' in html
    assert "URL.createObjectURL" in script
    assert "URL.revokeObjectURL" in script
    assert "syncPreview()" in script


def test_tools_all_image_uploads_preview_selection() -> None:
    html = client.get("/ui/health").text
    script = client.get("/static/tools.js").text
    for prefix in ("ocr", "fresh", "meal"):
        assert f'id="{prefix}PhotoPreview"' in html
        assert f'id="{prefix}PhotoPreviewImg"' in html
    assert "bindImagePreview" in script
    assert "URL.createObjectURL" in script
    assert "URL.revokeObjectURL" in script
    assert 'bindImagePreview($("ocrPhoto")' in script
    assert 'bindImagePreview($("freshPhoto")' in script
    assert 'bindImagePreview($("mealPhoto")' in script


def test_recipe_photo_preview_and_existing_case_photo_preview() -> None:
    recipes = client.get("/ui/recipes").text
    health_rules = client.get("/ui/health-rules").text
    assert 'id="dishPhotoPreview"' in recipes
    assert 'id="dishPhotoPreviewImg"' in recipes
    assert 'id="casePhotoPreview"' in health_rules
    assert 'id="casePhotoImg"' in health_rules
