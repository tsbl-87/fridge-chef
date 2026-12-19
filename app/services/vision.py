"""被动识图（T-106）：只在用户主动发图时识别菜品 / 食材，再按收藏画像优先推荐。"""

from __future__ import annotations

import base64
from collections.abc import Callable
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session, col, select

from app.config import settings
from app.models import Recipe, User
from app.services.favorite_profile import build_favorite_profile
from app.services.llm import get_shared_http_client
from app.services.metrics import metrics
from app.services.nutrition_context import build_nutrition_context
from app.services.recipe_engine import recommend_recipes
from app.services.recipe_gen import _extract_json

RECOGNITION_FAILURE_MESSAGE = (
    "没能准确识别出照片里的食材或菜品，你可以直接告诉我手边有什么食材，我来帮你推荐～"
)
RECOGNITION_PROMPT = """你是食物照片识别助手。只识别照片里的食材或成品菜品，忽略餐具、桌面、手、背景。
如果不是食物、照片过暗/模糊、看不清或拿不准，把 is_food 设为 false，菜品名留空，食材留空，不要猜。
只返回 JSON，不要解释：
{"is_food": true, "kind": "dish 或 ingredients", "dish_name": "菜名，无法确定就留空", "main_ingredients": ["可辨认的主要食材"], "note": "一句可选说明"}
食材最多 12 个，名称用常见中文名；不要输出品牌、菜单价格或背景物品。"""


class DishRecognition(BaseModel):
    is_food: bool = True
    kind: Literal["dish", "ingredients"] = "dish"
    dish_name: str = Field(default="", max_length=60)
    main_ingredients: list[str] = Field(default_factory=list, max_length=20)
    note: str = Field(default="", max_length=200)

    @field_validator("main_ingredients")
    @classmethod
    def clean_ingredients(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            text = str(value).strip()
            if text and text not in cleaned:
                cleaned.append(text)
        return cleaned


async def recognize_dish(
    image_bytes: bytes,
    mime_type: str,
    *,
    on_usage: Callable[[str, dict[str, Any] | None], None] | None = None,
) -> DishRecognition | None:
    """调用视觉模型识别。没有 Key、网络失败或无法解析时返回 None，页面使用固定话术。"""
    if not settings.vision_api_key:
        return None
    try:
        encoded = base64.b64encode(image_bytes).decode("ascii")
        payload = {
            "model": settings.vision_model,
            "temperature": 0,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": RECOGNITION_PROMPT},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                    },
                ],
            }],
        }
        headers = {"Authorization": "Bearer " + settings.vision_api_key}
        url = settings.vision_base_url.rstrip("/") + "/chat/completions"
        shared_client = get_shared_http_client()
        if shared_client is not None:
            response = await shared_client.post(
                url, json=payload, headers=headers, timeout=30
            )
        else:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(url, json=payload, headers=headers)
        if response.status_code >= 400:
            return None
        data = response.json()
        if isinstance(data, dict):
            usage = data.get("usage")
            usage_dict = usage if isinstance(usage, dict) else None
            metrics.record_llm_usage(settings.vision_model, usage_dict)
            if on_usage is not None:
                on_usage(settings.vision_model, usage_dict)
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = " ".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
        return DishRecognition.model_validate(_extract_json(content))
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        return None


MEAL_ESTIMATE_NOTICE = "没认出食物，请重拍或手动输入"
MEAL_ESTIMATE_DISCLAIMER = "AI 估算 ±20%，仅供参考"
MEAL_ESTIMATE_PROMPT = """你是餐盘营养估算助手。只看照片里的食物，忽略餐具、桌面、手、背景。
如果看不出食物/不是食物，只返回 {"is_food": false}。
只返回 JSON，不要解释：{"is_food": true, "dish_name": "菜名", "portion": "1 盘（约350g）", "calories_kcal": 520, "protein_g": 22, "carbs_g": 60, "fat_g": 20, "confidence": "low 或 medium 或 high"}
calories_kcal 是这一份食物的总热量（不是每 100g），protein_g / carbs_g / fat_g 单位克；
拿不准时给合理估算并降低 confidence。"""


class MealEstimate(BaseModel):
    is_food: bool = True
    dish_name: str = Field(default="", max_length=60)
    portion: str = Field(default="1 份", max_length=60)
    calories_kcal: float = Field(default=0, ge=0, le=5000)
    protein_g: float = Field(default=0, ge=0, le=500)
    carbs_g: float | None = Field(default=None, ge=0, le=1000)
    fat_g: float | None = Field(default=None, ge=0, le=1000)
    confidence: Literal["low", "medium", "high"] = "medium"


async def estimate_meal_from_image(
    image_bytes: bytes,
    mime_type: str,
    *,
    on_usage: Callable[[str, dict[str, Any] | None], None] | None = None,
) -> MealEstimate | None:
    """T-65 拍照记餐估算：没有 Key、网络失败或解析失败返回 None。"""
    if not settings.vision_api_key:
        return None
    try:
        encoded = base64.b64encode(image_bytes).decode("ascii")
        payload = {
            "model": settings.vision_model,
            "temperature": 0,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": MEAL_ESTIMATE_PROMPT},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                    },
                ],
            }],
        }
        headers = {"Authorization": "Bearer " + settings.vision_api_key}
        url = settings.vision_base_url.rstrip("/") + "/chat/completions"
        shared_client = get_shared_http_client()
        if shared_client is not None:
            response = await shared_client.post(url, json=payload, headers=headers, timeout=30)
        else:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(url, json=payload, headers=headers)
        if response.status_code >= 400:
            return None
        data = response.json()
        if isinstance(data, dict):
            usage = data.get("usage")
            usage_dict = usage if isinstance(usage, dict) else None
            metrics.record_llm_usage(settings.vision_model, usage_dict)
            if on_usage is not None:
                on_usage(settings.vision_model, usage_dict)
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = " ".join(
                str(part.get("text", "")) for part in content if isinstance(part, dict)
            )
        return MealEstimate.model_validate(_extract_json(content))
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        return None


def recommend_from_image(
    session: Session,
    user: User,
    recognition: DishRecognition,
    *,
    limit: int = 5,
) -> dict:
    """图里的食材 + 健身健康限制 + 收藏画像 → 3-5 道收藏优先的推荐。"""
    if (
        not recognition.is_food
        or not recognition.main_ingredients
        or limit < 1
    ):
        return {"recognized": False, "message": RECOGNITION_FAILURE_MESSAGE, "recommendations": []}
    context = build_nutrition_context(user)
    profile = build_favorite_profile(session, user.id or 0)
    recipes = list(
        session.exec(
            select(Recipe).where(
                col(Recipe.owner_id).is_(None) | (col(Recipe.owner_id) == user.id)
            )
        ).all()
    )
    rows = recommend_recipes(
        recipes,
        [],
        limit=min(5, max(3, limit)),
        goal=user.goal or None,
        extra_ingredients=list(recognition.main_ingredients),
        taste_prefs=list(user.taste_prefs or []),
        exclude_allergens=list(user.allergens or []),
        exclude_ingredient_terms=list(context.avoid_terms),
        favorite_recipe_ids=profile["favorite_ids"],
        favorite_profile=profile,
        diversify=True,
    )
    recommendations: list[dict] = []
    for row in rows:
        recipe = row["recipe"]
        is_favorite = bool(row.get("is_favorite"))
        recommendations.append({
            "recipe_id": recipe.id,
            "title": recipe.title,
            "description": recipe.description,
            "calories_kcal": recipe.calories_kcal,
            "protein_g": recipe.protein_g,
            "carbs_g": recipe.carbs_g,
            "fat_g": recipe.fat_g,
            "time_minutes": recipe.time_minutes,
            "difficulty": recipe.difficulty,
            "is_favorite": is_favorite,
            "badge": "你的收藏" if is_favorite else ("和你口味接近" if (row.get("profile_fit") or 0) >= 0.25 else "通用适配"),
            "reason": row.get("reason") or "",
            "matched_ingredients": row.get("matched_ingredients") or [],
            "missing_ingredients": row.get("missing_ingredients") or [],
        })
    if recommendations and not recommendations[0]["is_favorite"]:
        # 不伪造收藏匹配：收藏为空或全被饮食限制过滤时，如实说明这是相似 / 通用推荐。
        for item in recommendations:
            if item["is_favorite"]:
                item["badge"] = "你的收藏"
    recognized_text = ""
    if recognition.dish_name:
        recognized_text = recognition.dish_name + "；"
    recognized_text += "主要食材：" + "、".join(recognition.main_ingredients)
    has_favorite = any(item["is_favorite"] for item in recommendations)
    favorite_note = (
        "你的收藏已优先排在前面。"
        if has_favorite
        else "收藏里暂时没有匹配的菜，这次先按口味画像和通用适配来推荐。"
    )
    return {
        "recognized": True,
        "dish_name": recognition.dish_name,
        "main_ingredients": list(recognition.main_ingredients),
        "kind": recognition.kind,
        "message": "识别到：" + recognized_text,
        "recommendations": recommendations,
        "favorite_note": favorite_note,
        "favorite_match_count": sum(1 for item in recommendations if item["is_favorite"]),
        "disclaimer": "营养数字是估算，仅供参考，不构成医疗建议。",
    }
