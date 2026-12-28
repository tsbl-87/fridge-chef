"""SDD V1.0 视觉能力：营养表 OCR、新鲜度、短视频整餐与拍照记餐。"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Generator
from datetime import date, timedelta
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.routers import vision as vision_router
from app.services import vision as vision_service
from app.services.video_meal import extract_keyframes
from app.services.vision import FreshnessResult, MealEstimate, MedicalRecordExtraction, NutritionLabel


@pytest.fixture(autouse=True)
def vision_configured(monkeypatch) -> None:
    monkeypatch.setattr(vision_service.settings, "vision_api_key", "test-key")


@pytest.fixture()
def client_ctx() -> Generator:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str) -> dict[str, str]:
    res = client.post("/api/auth/register", json={"username": username, "password": "secret123"})
    assert res.status_code == 201, res.text
    return {"Authorization": "Bearer " + res.json()["access_token"]}


def _image_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (64, 64), (230, 220, 200)).save(buf, format="JPEG")
    return buf.getvalue()


def _picture(name: str = "label.jpg") -> dict:
    return {"photo": (name, _image_bytes(), "image/jpeg")}


def test_sdd_ocr_scales_by_serving_saves_and_checks_chronic_rules(client_ctx, monkeypatch) -> None:
    client, _ = client_ctx
    headers = _register(client, "OCR用户")
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    profile = client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "male", "age": 30, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "maintain", "fitness_goals": [],
            "chronic_tags": ["hypertension", "type2_diabetes"],
        },
    )
    assert profile.status_code == 200, profile.text

    async def fake_label(image_bytes: bytes, mime_type: str, *, on_usage=None):
        assert image_bytes and mime_type == "image/jpeg"
        if on_usage:
            on_usage("fake-vision", {"total_tokens": 3})
        return NutritionLabel(
            is_label=True, food_name="香辣牛肉干", calories_kcal=400, protein_g=40,
            carbs_g=20, fat_g=15, fiber_g=2, sodium_mg=1500, added_sugar_g=20,
        )

    monkeypatch.setattr(vision_service, "parse_nutrition_label", fake_label)
    save_file = _picture()
    res = client.post(
        "/api/vision/ocr", headers=headers, files=save_file,
        data={"serving_g": "50", "meal_type": "snack", "save": "false"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["recognized"] is True
    assert body["per_100g"]["calories_kcal"] == 400
    assert body["intake"]["calories_kcal"] == 200
    assert body["intake"]["protein_g"] == 20
    assert body["intake"]["sodium_mg"] == 750
    assert body["saved"] is False and body["meal_id"] is None
    codes = {flag["code"] for flag in body["risk_flags"]}
    assert {"high_sodium", "high_sugar"} <= codes
    assert client.get("/api/fitness/meals", headers=headers).json() == []

    saved = client.post(
        "/api/vision/ocr", headers=headers, files=_picture(),
        data={"serving_g": "50", "meal_type": "snack", "save": "true"},
    )
    assert saved.status_code == 200, saved.text
    saved_body = saved.json()
    assert saved_body["saved"] is True
    meal = client.get(f"/api/fitness/meals/{saved_body['meal_id']}", headers=headers).json()
    assert meal["source"] == "ocr" and meal["weight_g"] == 50
    assert meal["calories_kcal"] == 200 and meal["sodium_mg"] == 750
    assert meal["added_sugar_g"] == 10
    assert meal["risk_flags"]

    async def not_a_label(image_bytes: bytes, mime_type: str, *, on_usage=None):
        return None

    monkeypatch.setattr(vision_service, "parse_nutrition_label", not_a_label)
    bad = client.post("/api/vision/ocr", headers=headers, files=_picture(), data={"serving_g": "100"})
    assert bad.status_code == 200 and bad.json()["recognized"] is False


def test_sdd_freshness_level_advice_and_add_to_pantry(client_ctx, monkeypatch) -> None:
    client, _ = client_ctx
    headers = _register(client, "新鲜度用户")

    async def fresh(image_bytes: bytes, mime_type: str, *, on_usage=None):
        return FreshnessResult(
            is_food=True, food_name="菠菜", freshness_level="fresh", score=92, safe_to_eat=True,
            remaining_days_min=2, remaining_days_max=4, advice="叶片挺立，可以尽快食用。",
            storage_tip="冷藏并保持干燥。", confidence="high",
        )

    monkeypatch.setattr(vision_service, "inspect_freshness", fresh)
    res = client.post(
        "/api/vision/freshness", headers=headers, files=_picture(),
        data={"add_to_pantry": "false", "quantity": "1", "unit": "把"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["recognized"] is True and body["freshness_level"] == "fresh"
    assert body["freshness_label"] == "新鲜" and body["safe_to_eat"] is True
    assert body["remaining_days_min"] == 2 and body["saved_to_pantry"] is False
    expected = (date.today() + timedelta(days=2)).isoformat()
    assert body["suggested_expires_at"] == expected

    added = client.post(
        "/api/vision/freshness", headers=headers, files=_picture(),
        data={"add_to_pantry": "true", "quantity": "1", "unit": "把"},
    )
    assert added.status_code == 200 and added.json()["saved_to_pantry"] is True
    pantry = client.get("/api/pantry/items", headers=headers).json()
    items = pantry if isinstance(pantry, list) else pantry.get("items", [])
    assert any(item["name"] == "菠菜" and item["expires_at"] == expected for item in items)

    async def spoiled(image_bytes: bytes, mime_type: str, *, on_usage=None):
        return FreshnessResult(
            is_food=True, food_name="菠菜", freshness_level="spoiled", score=20, safe_to_eat=False,
            advice="发现霉斑，不要食用。", confidence="high",
        )

    monkeypatch.setattr(vision_service, "inspect_freshness", spoiled)
    bad = client.post(
        "/api/vision/freshness", headers=headers, files=_picture(),
        data={"add_to_pantry": "true", "quantity": "1", "unit": "把"},
    )
    assert bad.status_code == 200
    assert bad.json()["safe_to_eat"] is False and bad.json()["saved_to_pantry"] is False
    assert bad.json()["notice"] and "未加入冰箱" in bad.json()["notice"]


def test_sdd_photo_meal_records_macros_and_allows_manual_fix(client_ctx, monkeypatch) -> None:
    client, _ = client_ctx
    headers = _register(client, "拍照记餐SDD用户")

    async def fake_estimate(image_bytes: bytes, mime_type: str, *, on_usage=None):
        return MealEstimate(
            dish_name="番茄炒蛋配米饭", portion="1 盘（约 350g）", calories_kcal=520,
            protein_g=22, carbs_g=60, fat_g=20, confidence="medium",
        )

    monkeypatch.setattr(vision_service, "estimate_meal_from_image", fake_estimate)
    res = client.post(
        "/api/vision/meal-photo", headers=headers, files=_picture(),
        data={"meal_type": "lunch", "save": "true"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["recognized"] is True and body["saved"] is True
    meal_id = body["meal_id"]
    meal = client.get(f"/api/fitness/meals/{meal_id}", headers=headers).json()
    assert meal["source"] == "photo" and meal["dish_name"] == "番茄炒蛋配米饭"
    assert meal["calories_kcal"] == 520 and meal["carbs_g"] == 60 and meal["fat_g"] == 20
    assert "fibre" not in meal  # 字段统一用 fiber_g
    assert meal["fiber_g"] >= 0

    fixed = client.patch(
        f"/api/fitness/meals/{meal_id}", headers=headers,
        json={"dish_name": "米饭", "calories_kcal": 400, "protein_g": 10, "carbs_g": 80, "fat_g": 6},
    )
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["dish_name"] == "米饭" and fixed.json()["calories_kcal"] == 400

    async def not_food(image_bytes: bytes, mime_type: str, *, on_usage=None):
        return MealEstimate(is_food=False)

    monkeypatch.setattr(vision_service, "estimate_meal_from_image", not_food)
    no_food = client.post("/api/vision/meal-photo", headers=headers, files=_picture(), data={"save": "true"})
    assert no_food.status_code == 200 and no_food.json()["recognized"] is False and no_food.json()["saved"] is False


def test_sdd_video_meal_router_save_and_validation(client_ctx, monkeypatch) -> None:
    client, _ = client_ctx
    headers = _register(client, "短视频用户")

    async def fake_video(data: bytes, filename: str, *, on_usage=None):
        assert data and filename.endswith(".mp4")
        return {
            "recognized": True,
            "notice": "",
            "disclaimer": "AI 估算 ±20%",
            "keyframes": {"duration_seconds": 6.0, "extracted_count": 5, "kept_count": 3,
                          "duplicates_removed": 2, "frames_analyzed": 3, "timestamps": [1.0, 2.0, 4.0]},
            "dishes": [
                {"dish_name": "番茄炒蛋", "portion": "1 盘", "seen_frames": 2, "confidence": "medium",
                 "calories_kcal": 260, "protein_g": 18, "carbs_g": 14, "fat_g": 16},
                {"dish_name": "米饭", "portion": "1 碗", "seen_frames": 1, "confidence": "high",
                 "calories_kcal": 232, "protein_g": 5.2, "carbs_g": 51.8, "fat_g": 0.6},
            ],
            "totals": {"calories_kcal": 492, "protein_g": 23.2, "carbs_g": 65.8, "fat_g": 16.6},
            "dish_name": "视频整餐：番茄炒蛋、米饭",
        }

    monkeypatch.setattr(vision_router, "process_video_meal", fake_video)
    files = {"video": ("meal.mp4", b"\x00\x00\x00\x18ftypmp42 fake", "video/mp4")}
    preview = client.post(
        "/api/vision/video-meal", headers=headers, files=files,
        data={"meal_type": "dinner", "save": "false"},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["recognized"] is True and body["saved"] is False
    assert body["keyframes"]["kept_count"] == 3
    assert len(body["dishes"]) == 2 and body["totals"]["protein_g"] == 23.2
    assert client.get("/api/fitness/meals", headers=headers).json() == []

    saved = client.post(
        "/api/vision/video-meal", headers=headers, files=files,
        data={"meal_type": "dinner", "save": "true"},
    )
    assert saved.status_code == 200 and saved.json()["saved"] is True
    meal = client.get(f"/api/fitness/meals/{saved.json()['meal_id']}", headers=headers).json()
    assert meal["source"] == "video" and meal["meal_type"] == "dinner"
    assert meal["calories_kcal"] == 492 and meal["protein_g"] == 23.2
    assert meal["carbs_g"] == 65.8 and meal["fat_g"] == 16.6
    assert meal["sodium_mg"] is not None and meal["fiber_g"] >= 0

    # 非视频类型拒绝
    bad = client.post(
        "/api/vision/video-meal", headers=headers,
        files={"video": ("note.txt", b"hello", "text/plain")}, data={"meal_type": "lunch"},
    )
    assert bad.status_code == 415

    async def no_food(data: bytes, filename: str, *, on_usage=None):
        return {"recognized": False, "notice": "没认出", "dishes": [], "totals": {}, "keyframes": {}}

    monkeypatch.setattr(vision_router, "process_video_meal", no_food)
    no_hit = client.post(
        "/api/vision/video-meal", headers=headers, files=files, data={"meal_type": "lunch", "save": "true"},
    )
    assert no_hit.status_code == 200 and no_hit.json()["recognized"] is False and no_hit.json()["saved"] is False


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="需要 ffmpeg / ffprobe")
def test_sdd_video_keyframe_extraction_dedupes_identical_frames(tmp_path) -> None:
    video = tmp_path / "red.mp4"
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=1.2:r=5",
            "-c:v", "mpeg4", "-pix_fmt", "yuv420p", "-y", str(video),
        ],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = video.read_bytes()
    extraction = extract_keyframes(data, "red.mp4")
    assert 0.8 <= extraction["duration_seconds"] <= 2.0
    assert 3 <= extraction["extracted_count"] <= 5
    assert extraction["kept_count"] == 1  # 纯色视频多帧相同，只留 1 帧
    assert extraction["duplicates_removed"] == extraction["extracted_count"] - 1
    assert extraction["frames"] and extraction["frames"][0][:2] == b"\xff\xd8"


def test_sdd_ocr_upstream_failure_is_502_not_not_food(client_ctx, monkeypatch) -> None:
    client, _ = client_ctx
    headers = _register(client, "OCR服务失败")

    async def failed_parse(image_bytes: bytes, mime_type: str, *, on_usage=None):
        vision_service._LAST_VISION_ERROR.set(("ocr", "http_503"))
        return None

    monkeypatch.setattr(vision_service, "parse_nutrition_label", failed_parse)
    res = client.post("/api/vision/ocr", headers=headers, files=_picture())
    assert res.status_code == 502
    assert "视觉识别服务暂时不可用" in res.json()["detail"]


def test_medical_record_photo_returns_draft_and_maps_chronic_tags(client_ctx, monkeypatch) -> None:
    client, _ = client_ctx
    headers = _register(client, "病例拍照用户")

    async def fake_record(image_bytes: bytes, mime_type: str, *, on_usage=None):
        assert image_bytes and mime_type == "image/jpeg"
        if on_usage:
            on_usage("fake-vision", {"total_tokens": 5})
        return MedicalRecordExtraction(
            is_medical_record=True,
            record_text="……诊断：高血压、2型糖尿病……",
            diagnoses=["高血压", "2型糖尿病"],
            doctor_advice=["低盐饮食", "少喝含糖饮料"],
            summary="诊断：高血压、2型糖尿病；医嘱：低盐饮食，少喝含糖饮料",
            confidence="high",
        )

    monkeypatch.setattr(vision_service, "extract_medical_record", fake_record)
    res = client.post(
        "/api/vision/medical-record",
        headers=headers,
        files=_picture("case.jpg"),
        data={"consent": "true"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["recognized"] is True
    assert body["diagnoses"] == ["高血压", "2型糖尿病"]
    assert body["doctor_advice"] == ["低盐饮食", "少喝含糖饮料"]
    assert body["chronic_tags"] == ["type2_diabetes", "hypertension"]
    assert "不保存原图" in body["notice"]
    assert "不调整药物" in body["disclaimer"]

    no_consent = client.post(
        "/api/vision/medical-record",
        headers=headers,
        files=_picture("case.jpg"),
        data={"consent": "false"},
    )
    assert no_consent.status_code == 400
    assert "发送至第三方视觉模型" in no_consent.json()["detail"]


def test_medical_record_photo_not_recognized_and_upstream_failure(client_ctx, monkeypatch) -> None:
    client, _ = client_ctx
    headers = _register(client, "病例拍照失败")

    async def not_record(image_bytes: bytes, mime_type: str, *, on_usage=None):
        return None

    monkeypatch.setattr(vision_service, "extract_medical_record", not_record)
    res = client.post(
        "/api/vision/medical-record", headers=headers, files=_picture("case.jpg"),
        data={"consent": "true"},
    )
    assert res.status_code == 200 and res.json()["recognized"] is False

    async def failed(image_bytes: bytes, mime_type: str, *, on_usage=None):
        vision_service._LAST_VISION_ERROR.set(("medical_record", "http_503"))
        return None

    monkeypatch.setattr(vision_service, "extract_medical_record", failed)
    failed_res = client.post(
        "/api/vision/medical-record", headers=headers, files=_picture("case.jpg"),
        data={"consent": "true"},
    )
    assert failed_res.status_code == 502
    assert "视觉识别服务暂时不可用" in failed_res.json()["detail"]
