"""SDD V1.0 视觉能力：营养标签 OCR、食材新鲜度、短视频整餐、拍照记餐（自动记录）。"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from io import BytesIO
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from PIL import Image, ImageOps
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import get_session
from app.deps import get_current_user
from app.models import MealLog, PantryItem, User, utcnow
from app.schemas import MealType
from app.services import vision as vision_service
from app.services.ai_usage import ai_quota_guard, record_ai_usage_async, record_ai_usage_isolated
from app.services.diet_stats import local_day, meal_logs_for_day
from app.services.food_nutrition import estimate_dish_profile
from app.services.medical_rules import day_totals, detect_chronic_tags, evaluate_meal
from app.services.video_meal import VideoMealError, process_video_meal

router = APIRouter(prefix="/api/vision", tags=["vision"])
logger = logging.getLogger(__name__)

IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
FRESHNESS_LABELS = {
    "fresh": "新鲜",
    "slightly_stale": "略有放置",
    "stale": "不太新鲜",
    "spoiled": "疑似变质",
    "uncertain": "无法确定",
}
VIDEO_TYPES = {"video/mp4", "video/webm", "video/quicktime", "video/x-matroska", "video/x-m4v", "application/octet-stream"}
VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv", ".m4v"}


def _ensure_vision_configured() -> None:
    if not settings.vision_api_key and not settings.mock_vision:
        raise HTTPException(
            status_code=503,
            detail="视觉识别服务尚未开启（未配置视觉模型 Key）；请手动录入，或联系管理员配置 VISION_API_KEY。",
        )


def _sanitize_image(data: bytes, mime: str) -> tuple[bytes, str]:
    """校验真实图片格式、限制像素/尺寸并重新编码为无元数据 JPEG（剥 EXIF/GPS）。

    CVE-2026-137940（Pillow <=13.0.0）只在 ImageMath 对 mode-I 像素执行整数 DIV_I/MOD_I 时触发；
    本模块的调用面固定为 open/verify/exif_transpose/thumbnail/convert/save，不使用 ImageMath，
    且格式白名单排除可构造 mode-I 的 TIFF。新增图像处理步骤时必须保留此约束（见测试
    tests/test_pillow_cve_mitigation.py）。
    """
    from PIL import UnidentifiedImageError

    try:
        with Image.open(BytesIO(data)) as probe:
            if probe.format not in {"JPEG", "PNG", "WEBP"}:
                raise HTTPException(status_code=415, detail="只支持 JPG、PNG 或 WebP 图片。")
            width, height = probe.size
            if width < 16 or height < 16:
                raise HTTPException(status_code=400, detail="图片尺寸太小，无法识别。")
            if width * height > 24_000_000:
                raise HTTPException(status_code=413, detail="图片像素过大，请压缩后再上传。")
            probe.verify()
        with Image.open(BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((1600, 1600))
            if "A" in image.getbands():
                background = Image.new("RGB", image.size, "white")
                background.paste(image, mask=image.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            out = BytesIO()
            image.save(out, format="JPEG", quality=88, optimize=True)
            return out.getvalue(), "image/jpeg"
    except HTTPException:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise HTTPException(status_code=415, detail="不是有效的 JPG、PNG 或 WebP 图片。") from exc


async def _read_image(photo: UploadFile, *, max_mb: int = 10) -> tuple[bytes, str]:
    mime = (photo.content_type or "").strip().lower()
    if mime == "image/jpg":
        mime = "image/jpeg"
    if mime not in IMAGE_TYPES:
        raise HTTPException(status_code=415, detail="只支持 JPG、PNG 或 WebP 图片。")
    data = await photo.read(max_mb * 1024 * 1024 + 1)
    if not data:
        raise HTTPException(status_code=400, detail="图片不能为空")
    if len(data) > max_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"图片不能超过 {max_mb} MB。")
    # 真实解码在原始 Content-Type 之外再校验；返回剥离 EXIF/GPS 的重编码 JPEG。
    return await run_in_threadpool(_sanitize_image, data, mime)


async def _record_usages(session: Session, user_id: int, operation: str, usages: list[tuple[str, dict | None]]) -> None:
    for model, usage in usages:
        await record_ai_usage_async(
            session.get_bind(), user_id=user_id, operation=operation, model=model, usage=usage
        )


def _candidate_for(
    user: User,
    name: str,
    *,
    calories: float,
    protein: float,
    carbs: float | None,
    fat: float | None,
    added_sugar: float | None = None,
    sodium: float | None = None,
    gi: int | None = None,
    purine: str | None = None,
    fiber: float | None = None,
    eaten_at: datetime,
    session: Session,
    exclude_id: int | None = None,
    weight_g: float | None = None,
    food_groups: list[str] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    profile = estimate_dish_profile(
        session,
        name,
        calories_kcal=calories,
        protein_g=protein,
        carbs_g=carbs,
        fat_g=fat,
        fiber_g=fiber,
        added_sugar_g=added_sugar,
        sodium_mg=sodium,
        gi_value=gi,
        purine_level=purine,
        food_groups=food_groups,
    )
    candidate = MealLog(
        user_id=user.id or 0,
        dish_name=name,
        calories_kcal=int(round(calories)),
        protein_g=round(protein, 1),
        carbs_g=float(profile["carbs_g"]),
        fat_g=float(profile["fat_g"]),
        fiber_g=float(profile["fiber_g"]),
        added_sugar_g=float(profile["added_sugar_g"]),
        sodium_mg=float(profile["sodium_mg"]),
        gi_value=profile["gi_value"],
        purine_level=profile["purine_level"],
        purine_mg=profile["purine_mg"],
        weight_g=weight_g,
    )
    others = [row for row in meal_logs_for_day(session, user.id or 0, local_day(eaten_at)) if row.id != exclude_id]
    flags = evaluate_meal(user, {**profile, "calories_kcal": calories, "protein_g": protein}, day_totals([*others, candidate]))
    profile["risk_flags"] = flags
    return profile, flags


def _build_meal(
    user: User,
    name: str,
    profile: dict[str, Any],
    *,
    source: str,
    meal_type: str,
    eaten_at: datetime,
    servings: float,
    weight_g: float | None,
    calories: float,
    protein: float,
) -> MealLog:
    return MealLog(
        user_id=user.id or 0,
        dish_name=name[:80],
        source=source,
        meal_type=meal_type,
        servings=servings,
        eaten_at=eaten_at,
        calories_kcal=int(round(calories)),
        protein_g=round(protein, 1),
        weight_g=weight_g,
        carbs_g=float(profile["carbs_g"]),
        fat_g=float(profile["fat_g"]),
        fiber_g=float(profile["fiber_g"]),
        added_sugar_g=float(profile["added_sugar_g"]),
        sodium_mg=float(profile["sodium_mg"]),
        gi_value=profile["gi_value"],
        purine_level=profile["purine_level"],
        purine_mg=profile["purine_mg"],
        food_groups=profile["food_groups"],
        risk_flags=profile["risk_flags"],
    )


@router.post("/ocr", summary="预包装食品营养表 OCR：解析每 100g，按食用量折算并可选择入账")
@ai_quota_guard
async def nutrition_label_ocr(
    photo: UploadFile = File(...),
    serving_g: float = Form(default=100, ge=1, le=5000),
    meal_type: MealType = Form(default="snack"),
    save: bool = Form(default=False),
    eaten_at: datetime | None = Form(default=None),
    dish_name: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _ensure_vision_configured()
    image_bytes, mime = await _read_image(photo)
    user_id = current_user.id or 0
    usages: list[tuple[str, dict | None]] = []
    try:
        label = await vision_service.parse_nutrition_label(
            image_bytes, mime, on_usage=lambda model, usage: usages.append((model, usage))
        )
    finally:
        await _record_usages(session, user_id, "vision_ocr", usages)
    if label is None or not label.is_label:
        if vision_service.consume_vision_error("ocr"):
            raise HTTPException(status_code=502, detail="视觉识别服务暂时不可用，请稍后重试或手动录入营养表。")
        return {"recognized": False, "notice": vision_service.NUTRITION_LABEL_NOTICE}

    def _value(name: str) -> float | None:
        return getattr(label, name)

    per100_raw = {
        "calories_kcal": _value("calories_kcal"),
        "protein_g": _value("protein_g"),
        "carbs_g": _value("carbs_g"),
        "fat_g": _value("fat_g"),
        "fiber_g": _value("fiber_g"),
        "sodium_mg": _value("sodium_mg"),
        "added_sugar_g": _value("added_sugar_g"),
    }
    if per100_raw["calories_kcal"] is None:
        energy = (
            (per100_raw["protein_g"] or 0) * 4
            + (per100_raw["carbs_g"] or 0) * 4
            + (per100_raw["fat_g"] or 0) * 9
        )
        per100_raw["calories_kcal"] = round(energy, 1) if energy > 0 else None
    factor = float(serving_g) / 100.0
    intake = {key: (round(value * factor, 1) if value is not None else None) for key, value in per100_raw.items()}
    name = (dish_name or "").strip() or label.food_name.strip() or "预包装食品"
    eaten = eaten_at or utcnow()
    if eaten.tzinfo is None:
        eaten = eaten.replace(tzinfo=utcnow().tzinfo)
    profile, flags = _candidate_for(
        current_user,
        name,
        calories=float(intake["calories_kcal"] or 0),
        protein=float(intake["protein_g"] or 0),
        carbs=intake["carbs_g"],
        fat=intake["fat_g"],
        added_sugar=intake["added_sugar_g"],
        sodium=intake["sodium_mg"],
        fiber=intake["fiber_g"],
        eaten_at=eaten,
        session=session,
        weight_g=float(serving_g),
    )
    response: dict[str, Any] = {
        "recognized": True,
        "food_name": name,
        "serving_description": label.serving_description,
        "per_100g": per100_raw,
        "serving_g": float(serving_g),
        "intake": {
            **intake,
            "calories_kcal": round(float(intake["calories_kcal"] or 0), 1),
            "protein_g": round(float(intake["protein_g"] or 0), 1),
            "carbs_g": profile["carbs_g"],
            "fat_g": profile["fat_g"],
            "fiber_g": profile["fiber_g"],
            "added_sugar_g": profile["added_sugar_g"],
            "sodium_mg": profile["sodium_mg"],
        },
        "risk_flags": flags,
        "saved": False,
        "meal_id": None,
        "notice": "识别结果请与实物营养标签核对；缺失的营养素由菜名估算补齐。",
        "disclaimer": "营养数值来自图片识别与估算，仅供参考，不构成医疗建议。",
    }
    if save:
        profile["risk_flags"] = flags
        meal = _build_meal(
            current_user,
            name,
            profile,
            source="ocr",
            meal_type=meal_type,
            eaten_at=eaten,
            servings=1.0,
            weight_g=float(serving_g),
            calories=float(intake["calories_kcal"] or 0),
            protein=float(intake["protein_g"] or 0),
        )
        session.add(meal)
        session.commit()
        session.refresh(meal)
        response["saved"] = True
        response["meal_id"] = meal.id
    return response


@router.post(
    "/medical-record",
    summary="病例照片识别：提取诊断和饮食/生活医嘱，返回待核对草稿，不自动保存",
)
@ai_quota_guard
async def medical_record_photo(
    photo: UploadFile = File(...),
    consent: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if not consent:
        raise HTTPException(
            status_code=400,
            detail="请先确认同意：病例照片会发送至第三方视觉模型处理。",
        )
    _ensure_vision_configured()
    image_bytes, mime = await _read_image(photo)
    user_id = current_user.id or 0
    usages: list[tuple[str, dict | None]] = []
    try:
        record = await vision_service.extract_medical_record(
            image_bytes,
            mime,
            on_usage=lambda model, usage: usages.append((model, usage)),
        )
    finally:
        await _record_usages(session, user_id, "vision_medical_record", usages)
    if record is None:
        if vision_service.consume_vision_error("medical_record"):
            raise HTTPException(
                status_code=502,
                detail="视觉识别服务暂时不可用，请稍后重试或手动填写病例。",
            )
        return {
            "recognized": False,
            "notice": vision_service.MEDICAL_RECORD_NOTICE,
        }

    diagnoses = list(record.diagnoses or [])
    advice = list(record.doctor_advice or [])
    parts: list[str] = []
    if diagnoses:
        parts.append("诊断：" + "、".join(diagnoses))
    if advice:
        parts.append("医嘱：" + "；".join(advice))
    summary = (record.summary.strip() or "；".join(parts) or record.record_text.strip())[:500]
    return {
        "recognized": True,
        "diagnoses": diagnoses,
        "doctor_advice": advice,
        "record_text": record.record_text,
        "summary": summary,
        "chronic_tags": detect_chronic_tags(diagnoses),
        "confidence": record.confidence,
        "notice": "识别结果来自病例照片，可能看错；请核对文字和慢病标签后再保存。照片只用于本次识别，不保存原图。",
        "disclaimer": "只提取病例里的诊断和饮食/生活医嘱，不新增诊断、不调整药物；具体治疗和用药请遵医嘱。",
    }


@router.post("/freshness", summary="食材新鲜度识别：分级、食用与保存建议、剩余天数，可一键加入冰箱")
@ai_quota_guard
async def freshness_check(
    photo: UploadFile = File(...),
    add_to_pantry: bool = Form(default=False),
    quantity: float = Form(default=1, gt=0),
    unit: str = Form(default="份", min_length=1, max_length=20),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _ensure_vision_configured()
    image_bytes, mime = await _read_image(photo)
    user_id = current_user.id or 0
    usages: list[tuple[str, dict | None]] = []
    try:
        result = await vision_service.inspect_freshness(
            image_bytes, mime, on_usage=lambda model, usage: usages.append((model, usage))
        )
    finally:
        await _record_usages(session, user_id, "vision_freshness", usages)
    if result is None:
        if vision_service.consume_vision_error("freshness"):
            raise HTTPException(status_code=502, detail="视觉识别服务暂时不可用，请稍后重试或手动判断新鲜度。")
        return {"recognized": False, "notice": vision_service.FRESHNESS_NOTICE}
    today = datetime.now().astimezone().date()
    suggested_expiry: str | None = None
    if result.safe_to_eat and result.remaining_days_min is not None:
        try:
            suggested_expiry = (today + timedelta(days=int(result.remaining_days_min))).isoformat()
        except OverflowError:
            suggested_expiry = None
    response: dict[str, Any] = {
        "recognized": True,
        "food_name": result.food_name.strip(),
        "freshness_level": result.freshness_level,
        "freshness_label": FRESHNESS_LABELS.get(result.freshness_level, "无法确定"),
        "score": result.score,
        "safe_to_eat": bool(result.safe_to_eat),
        "remaining_days_min": result.remaining_days_min,
        "remaining_days_max": result.remaining_days_max,
        "advice": result.advice or ("建议不要食用。" if not result.safe_to_eat else "尽快食用。"),
        "storage_tip": result.storage_tip,
        "confidence": result.confidence,
        "suggested_expires_at": suggested_expiry,
        "saved_to_pantry": False,
        "pantry_item_id": None,
        "notice": "只根据照片外观判断，可能有误；食用前请再闻气味、摸质地并核对实际保质期。",
        "disclaimer": "AI 新鲜度判断仅供参考，不保证食品安全；变质疑似的食材请勿食用。",
    }
    if add_to_pantry:
        if result.safe_to_eat and result.freshness_level != "spoiled":
            pantry = PantryItem(
                user_id=user_id,
                name=result.food_name.strip()[:50],
                quantity=float(quantity),
                unit=unit.strip() or "份",
                category="食材",
                expires_at=date.fromisoformat(suggested_expiry) if suggested_expiry else None,
                source="vision_freshness",
            )
            session.add(pantry)
            session.commit()
            session.refresh(pantry)
            response["saved_to_pantry"] = True
            response["pantry_item_id"] = pantry.id
            response["pantry_item"] = {
                "id": pantry.id,
                "name": pantry.name,
                "quantity": pantry.quantity,
                "unit": pantry.unit,
                "expires_at": pantry.expires_at.isoformat() if pantry.expires_at else None,
            }
        else:
            response["notice"] = "识别为疑似变质或无法确认安全，未加入冰箱；请先人工确认，不要食用有风险的食材。"
    return response


@router.post("/video-meal", summary="用餐短视频整餐识别：3-5 关键帧去重 → 汇总营养 → 可存入对应餐次")
@ai_quota_guard
async def video_meal(
    video: UploadFile = File(...),
    meal_type: MealType = Form(default="lunch"),
    save: bool = Form(default=False),
    eaten_at: datetime | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _ensure_vision_configured()
    mime = (video.content_type or "").strip().lower()
    filename = video.filename or "meal.mp4"
    from pathlib import Path

    suffix = Path(filename).suffix.lower()
    if mime not in VIDEO_TYPES and suffix not in VIDEO_SUFFIXES:
        raise HTTPException(status_code=415, detail="只支持 MP4、WebM、MOV 等短视频格式。")
    max_bytes = 40 * 1024 * 1024
    data = await video.read(max_bytes + 1)
    if not data:
        raise HTTPException(status_code=400, detail="视频不能为空")
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail="视频不能超过 40 MB，请剪短到 10 秒内。")
    user_id = current_user.id or 0
    engine = session.get_bind()

    def _record_frame_usage(model: str, usage: dict | None) -> None:
        """每帧完成就独立落账：后续帧超时/进程异常不丢已发生的 token 消耗。"""
        try:
            record_ai_usage_isolated(
                engine, user_id=user_id, operation="vision_video_meal", model=model, usage=usage
            )
        except Exception:  # noqa: BLE001
            logger.exception("逐帧视觉 usage 记账失败 user=%s", user_id)

    try:
        result = await process_video_meal(
            data, filename, on_usage=_record_frame_usage
        )
    except VideoMealError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not result.get("recognized"):
        notice = result.get("notice", "")
        if (result.get("keyframes") or {}).get("partial"):
            notice = "部分关键帧识别超时或失败，结果可能不完整；请重试或手动记一餐。"
        return {**result, "notice": notice, "saved": False, "meal_id": None}
    eaten = eaten_at or utcnow()
    if eaten.tzinfo is None:
        eaten = eaten.replace(tzinfo=utcnow().tzinfo)
    totals = result["totals"]
    name = result.get("dish_name") or "视频整餐"
    profile, flags = _candidate_for(
        current_user,
        name,
        calories=float(totals.get("calories_kcal") or 0),
        protein=float(totals.get("protein_g") or 0),
        carbs=float(totals.get("carbs_g") or 0),
        fat=float(totals.get("fat_g") or 0),
        eaten_at=eaten,
        session=session,
    )
    result.update({
        "recognized": True,
        "risk_flags": flags,
        "saved": False,
        "meal_id": None,
        "food_groups": profile["food_groups"],
        "notice": "视频为逐帧估算：同名菜品取平均，不同菜品求和；结果可能偏差，请在确认前核对。",
    })
    if save:
        meal = _build_meal(
            current_user,
            name,
            profile,
            source="video",
            meal_type=meal_type,
            eaten_at=eaten,
            servings=1.0,
            weight_g=None,
            calories=float(totals.get("calories_kcal") or 0),
            protein=float(totals.get("protein_g") or 0),
        )
        session.add(meal)
        session.commit()
        session.refresh(meal)
        result["saved"] = True
        result["meal_id"] = meal.id
    return result


@router.post("/meal-photo", summary="菜品照片识别并记一餐：识别菜名与估算营养，可保存、可再手动修正")
@ai_quota_guard
async def photo_meal_record(
    photo: UploadFile = File(...),
    meal_type: MealType = Form(default="lunch"),
    save: bool = Form(default=False),
    eaten_at: datetime | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _ensure_vision_configured()
    image_bytes, mime = await _read_image(photo)
    user_id = current_user.id or 0
    usages: list[tuple[str, dict | None]] = []
    try:
        estimate = await vision_service.estimate_meal_from_image(
            image_bytes, mime, on_usage=lambda model, usage: usages.append((model, usage))
        )
    finally:
        await _record_usages(session, user_id, "vision_photo_meal", usages)
    if estimate is None or not estimate.is_food or not estimate.dish_name.strip():
        return {"recognized": False, "notice": vision_service.MEAL_ESTIMATE_NOTICE, "saved": False, "meal_id": None}
    eaten = eaten_at or utcnow()
    if eaten.tzinfo is None:
        eaten = eaten.replace(tzinfo=utcnow().tzinfo)
    name = estimate.dish_name.strip()
    profile, flags = _candidate_for(
        current_user,
        name,
        calories=float(estimate.calories_kcal),
        protein=float(estimate.protein_g),
        carbs=estimate.carbs_g,
        fat=estimate.fat_g,
        eaten_at=eaten,
        session=session,
    )
    response: dict[str, Any] = {
        "recognized": True,
        "dish_name": name,
        "portion": estimate.portion,
        "calories_kcal": round(estimate.calories_kcal),
        "protein_g": round(estimate.protein_g, 1),
        "carbs_g": profile["carbs_g"],
        "fat_g": profile["fat_g"],
        "fiber_g": profile["fiber_g"],
        "added_sugar_g": profile["added_sugar_g"],
        "sodium_mg": profile["sodium_mg"],
        "gi_value": profile["gi_value"],
        "purine_level": profile["purine_level"],
        "food_groups": profile["food_groups"],
        "confidence": estimate.confidence,
        "risk_flags": flags,
        "saved": False,
        "meal_id": None,
        "notice": "识别草稿已生成，可修改后再保存；营养值是 AI 估算 ±20%。",
        "disclaimer": vision_service.MEAL_ESTIMATE_DISCLAIMER,
    }
    if save:
        meal = _build_meal(
            current_user,
            name,
            profile,
            source="photo",
            meal_type=meal_type,
            eaten_at=eaten,
            servings=1.0,
            weight_g=None,
            calories=float(estimate.calories_kcal),
            protein=float(estimate.protein_g),
        )
        session.add(meal)
        session.commit()
        session.refresh(meal)
        response["saved"] = True
        response["meal_id"] = meal.id
        response["notice"] = "已记入今日饮食；可在记录里修改或撤销。"
    return response
