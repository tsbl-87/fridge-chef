"""被动识图（T-106）：只在用户主动发图时识别菜品 / 食材，再按收藏画像优先推荐。"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from collections.abc import AsyncIterator, Callable
from contextvars import ContextVar
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlmodel import Session, col, select

from app.config import settings
from app.models import Recipe, User
from app.services.favorite_profile import build_favorite_profile
from app.services.llm import chat_stream_options, get_shared_http_client
from app.services.metrics import metrics
from app.services.nutrition_context import build_nutrition_context
from app.services.recipe_engine import recommend_recipes
from app.services.recipe_gen import _extract_json

_LAST_VISION_ERROR: ContextVar[tuple[str, str] | None] = ContextVar("fridgechef_last_vision_error", default=None)


def consume_vision_error(operation: str) -> str | None:
    """本请求是否因上游/配置/解析失败返回 None（用于区分“不是食物”与“服务失败”）。"""
    value = _LAST_VISION_ERROR.get()
    _LAST_VISION_ERROR.set(None)
    if value is not None and value[0] == operation:
        return value[1]
    return None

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
    """调用视觉模型识别菜品/食材；失败返回 None，并统一走重试/指标/错误分类。"""
    result = await _vision_json(
        RECOGNITION_PROMPT, image_bytes, mime_type, DishRecognition,
        on_usage=on_usage, operation="recognize",
    )
    return result if isinstance(result, DishRecognition) else None


STREAM_RECIPE_PROMPT = """你是家常菜助手。先看照片识别菜品或食材；只识别食物，忽略餐具、桌面、手和背景。
如果不是食物、照片过暗/模糊/拿不准，is_food 设为 false，菜品名和食材留空，不要猜。
如果能看到成品菜，再写一份可照着做的家常菜说明；照片看不清的调料按这道菜的常见家常做法补充，不虚构照片里的具体细节。

严格按以下格式输出，不要代码块、不要额外解释：
第一行只输出一行合法 JSON：
{"is_food": true, "kind": "dish 或 ingredients", "dish_name": "常见菜名", "main_ingredients": ["照片里可辨认的主要食材，最多10个"]}
从第二行开始输出给用户看的纯文本菜谱正文，不要重复 JSON，不要用 Markdown 星号或井号。正文包含：
菜名（可带常见别名）；
食材：主料和调料，带大致用量；
特点：一句话口感和下饭特点；
家常做法：按顺序编号的 3 步左右，每步不超过 60 字；
小技巧：1-2 条关键技巧；
最后一句追问，例如问要不要另一个口味版本的小技巧。
如果只是生食材不是成品，kind 用 ingredients，正文给一个最合适的家常做法建议。"""


def _stream_json_object_end(text: str, start: int) -> int:
    """返回从 start 开始的 JSON 对象结束位置；字符串内的花括号与转义不计数。"""
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def _extract_stream_recipe_head(buffer: str) -> tuple[DishRecognition, str] | None:
    """取流式开头的元数据 JSON；返回 (识别结果, JSON 之后的原文)。"""
    start = buffer.find("{")
    if start < 0:
        return None
    end = _stream_json_object_end(buffer, start)
    if end < 0:
        return None
    try:
        payload = json.loads(buffer[start : end + 1])
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict) or "is_food" not in payload or "main_ingredients" not in payload:
        return None
    try:
        recognition = DishRecognition.model_validate(payload)
    except ValidationError:
        return None
    rest = buffer[end + 1 :]
    return recognition, rest


def _clean_stream_recipe_body(text: str) -> str:
    """去掉元数据/正文之间的空行和代码围栏。"""
    cleaned = text.lstrip()
    while cleaned.startswith("```"):
        newline = cleaned.find("\n")
        if newline < 0:
            return ""
        cleaned = cleaned[newline + 1 :].lstrip()
    return cleaned


def _vision_stream_content(delta: dict[str, Any]) -> str:
    content = delta.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return ""


async def stream_recipe_from_image(
    image_bytes: bytes,
    mime_type: str,
    *,
    on_usage: Callable[[str, dict[str, Any] | None], None] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """流式识图：先回元数据，再把完整菜谱正文按模型增量交给调用方。

    事件：delta(text) / done(recognition) / error(message)。
    """
    started = time.monotonic()
    if not settings.vision_api_key:
        yield {"type": "error", "message": "视觉识别服务尚未开启（未配置视觉模型 Key）；请手动录入。"}
        return
    timeout = settings.vision_timeout_seconds
    encoded = base64.b64encode(image_bytes).decode("ascii")
    payload: dict[str, Any] = {
        "model": settings.vision_model,
        "temperature": 0,
        "max_tokens": 600,
        "stream": True,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": STREAM_RECIPE_PROMPT},
                {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{encoded}"}},
            ],
        }],
    }
    payload.update(chat_stream_options(settings.vision_model))
    if str(settings.vision_model or "").lower().startswith("doubao-"):
        payload["stream_options"] = {"include_usage": True}
    headers = {"Authorization": "Bearer " + settings.vision_api_key}
    url = settings.vision_base_url.rstrip("/") + "/chat/completions"
    metadata: DishRecognition | None = None
    header_buffer = ""
    usage_dict: dict[str, Any] | None = None
    outcome = "ok"
    failure_cause = ""
    error_emitted = False
    client: httpx.AsyncClient | None = None
    try:
        shared_client = get_shared_http_client()
        if shared_client is not None:
            response_context = shared_client.stream("POST", url, json=payload, headers=headers, timeout=timeout)
        else:
            client = httpx.AsyncClient(timeout=timeout)
            response_context = client.stream("POST", url, json=payload, headers=headers, timeout=timeout)
        try:
            async with response_context as response:
                if response.status_code >= 400:
                    outcome = "upstream_error"
                    failure_cause = f"http_{response.status_code}"
                    metrics.record_vision(
                        "recognize_stream", outcome, (time.monotonic() - started) * 1000.0,
                        failure_cause=failure_cause,
                    )
                    yield {"type": "error", "message": "视觉识别服务暂时不可用，请稍后重试或直接输入食材。"}
                    return
                async for raw_line in response.aiter_lines():
                    line = raw_line.strip()
                    if not line.startswith("data:"):
                        continue
                    data_text = line[5:].strip()
                    if data_text == "[DONE]":
                        break
                    try:
                        data = json.loads(data_text)
                    except ValueError:
                        continue
                    if isinstance(data.get("usage"), dict):
                        usage_dict = data["usage"]
                    choices = data.get("choices")
                    if not isinstance(choices, list):
                        continue
                    for choice in choices:
                        if not isinstance(choice, dict):
                            continue
                        delta = choice.get("delta") or {}
                        if not isinstance(delta, dict):
                            continue
                        content = _vision_stream_content(delta)
                        if not content:
                            continue
                        if metadata is None:
                            header_buffer += content
                            parsed = _extract_stream_recipe_head(header_buffer)
                            if parsed is None:
                                if len(header_buffer) > 4096:
                                    outcome = "parse_error"
                                    failure_cause = "metadata_too_long"
                                    metrics.record_vision(
                                        "recognize_stream", outcome, (time.monotonic() - started) * 1000.0,
                                        failure_cause=failure_cause,
                                    )
                                    yield {"type": "error", "message": "没能准确识别出照片里的食材或菜品，请重试。"}
                                    return
                                continue
                            metadata, rest = parsed
                            body = _clean_stream_recipe_body(rest)
                            if body:
                                yield {"type": "delta", "text": body}
                        else:
                            yield {"type": "delta", "text": content}
        finally:
            if shared_client is None and client is not None:
                await client.aclose()
    except httpx.HTTPError as exc:
        outcome = "upstream_error"
        failure_cause = type(exc).__name__
        error_emitted = True
        yield {"type": "error", "message": "视觉识别服务暂时不可用，请稍后重试或直接输入食材。"}
    if usage_dict is not None:
        metrics.record_llm_usage(settings.vision_model, usage_dict)
        if on_usage is not None:
            on_usage(settings.vision_model, usage_dict)
    if metadata is None and outcome == "ok":
        outcome = "parse_error"
        failure_cause = "metadata_missing"
    elapsed_ms = (time.monotonic() - started) * 1000.0
    metrics.record_vision("recognize_stream", outcome, elapsed_ms, failure_cause=failure_cause)
    if metadata is None:
        if not error_emitted:
            _LAST_VISION_ERROR.set(("recognize_stream", "metadata_missing"))
            yield {"type": "error", "message": "没能准确识别出照片里的食材或菜品，请重试。"}
        return
    if outcome != "ok":
        _LAST_VISION_ERROR.set(("recognize_stream", failure_cause or outcome))
    yield {"type": "done", "recognition": metadata}


MEAL_ESTIMATE_NOTICE = "没认出食物，请重拍或手动输入"
MEAL_ESTIMATE_DISCLAIMER = "AI 粗估（误差未校准），仅供参考"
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
    """T-65 拍照记餐估算：没有 Key、网络失败或解析失败返回 None；统一走重试/指标。"""
    result = await _vision_json(
        MEAL_ESTIMATE_PROMPT, image_bytes, mime_type, MealEstimate,
        on_usage=on_usage, operation="meal_estimate",
    )
    return result if isinstance(result, MealEstimate) else None


def recommend_from_image(
    session: Session,
    user: User,
    recognition: DishRecognition,
    *,
    limit: int = 5,
    answer_text: str | None = None,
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
        prefer_high_quality_protein=bool(
            getattr(user, "prefer_high_quality_protein", True)
        ),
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
            "protein_fit": row.get("protein_fit") or 0.0,
            "protein_badge": row.get("protein_badge") or "",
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
    message = "识别到：" + recognized_text
    if answer_text and answer_text.strip():
        message = answer_text.strip()
    return {
        "recognized": True,
        "dish_name": recognition.dish_name,
        "main_ingredients": list(recognition.main_ingredients),
        "kind": recognition.kind,
        "message": message,
        "recommendations": recommendations,
        "favorite_note": favorite_note,
        "favorite_match_count": sum(1 for item in recommendations if item["is_favorite"]),
        "disclaimer": "营养数字是估算，仅供参考，不构成医疗建议。",
    }


# ---------------------------------------------------------------------------
# SDD V1.0 增加的视觉能力：营养标签 OCR、食材新鲜度、视频整餐在独立服务中。
# ---------------------------------------------------------------------------
NUTRITION_LABEL_NOTICE = "没能看清营养成分表，请把标签拍正、拍全并保证光线充足，或手动输入。"
NUTRITION_LABEL_PROMPT = """你是预包装食品营养成分表 OCR 助手。只读取照片里的营养成分表，忽略包装上的广告和品牌宣称。
如果看不清或不是营养成分表，返回 {"is_label": false}。只返回 JSON，不要解释：
{"is_label": true, "food_name": "食品名（有就填，没有留空）", "serving_description": "标签上的每份规格，如 每100克 / 每份30克",
 "calories_kcal": 每100克能量（千卡）, "protein_g": 每100克蛋白质克数, "carbs_g": 每100克碳水克数, "fat_g": 每100克脂肪克数,
 "fiber_g": 每100克膳食纤维克数（没有填 null）, "sodium_mg": 每100克钠毫克数, "added_sugar_g": 每100克添加糖或糖克数（没有填 null）,
 "energy_kj_per_100g": 每100克能量（千焦，没有填 null）}
数值必须是每 100 克的数字；只有千焦时用 calories_kcal = 千焦 / 4.184 换算并保留 1 位小数。没有标示的营养素填 null，不要猜。"""


class NutritionLabel(BaseModel):
    is_label: bool = True
    food_name: str = Field(default="", max_length=80)
    serving_description: str = Field(default="", max_length=80)
    calories_kcal: float | None = Field(default=None, ge=0, le=5000)
    protein_g: float | None = Field(default=None, ge=0, le=500)
    carbs_g: float | None = Field(default=None, ge=0, le=1000)
    fat_g: float | None = Field(default=None, ge=0, le=1000)
    fiber_g: float | None = Field(default=None, ge=0, le=300)
    sodium_mg: float | None = Field(default=None, ge=0, le=20000)
    added_sugar_g: float | None = Field(default=None, ge=0, le=1000)
    energy_kj_per_100g: float | None = Field(default=None, ge=0, le=20000)


async def _vision_json(
    prompt: str,
    image_bytes: bytes,
    mime_type: str,
    model_cls: type[Any],
    *,
    on_usage: Callable[[str, dict[str, Any] | None], None] | None = None,
    timeout: float | None = None,
    operation: str = "vision",
) -> Any | None:
    """把图片和结构化 Prompt 发给视觉模型；429/5xx/网络错误有限重试一次，记录结果指标。"""
    started = time.monotonic()

    def _record(outcome: str, cause: str = "") -> None:
        metrics.record_vision(operation, outcome, (time.monotonic() - started) * 1000.0, failure_cause=cause)
        if outcome != "ok":
            _LAST_VISION_ERROR.set((operation, cause or outcome))

    if not settings.vision_api_key:
        _record("not_configured", "missing_key")
        return None
    _LAST_VISION_ERROR.set(None)
    timeout = settings.vision_timeout_seconds if timeout is None else timeout
    try:
        encoded = base64.b64encode(image_bytes).decode("ascii")
        payload = {
            "model": settings.vision_model,
            "temperature": 0,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{encoded}"}},
                ],
            }],
        }
        headers = {"Authorization": "Bearer " + settings.vision_api_key}
        url = settings.vision_base_url.rstrip("/") + "/chat/completions"
        shared_client = get_shared_http_client()
        response = None
        last_error = ""
        for attempt in range(2):
            try:
                if shared_client is not None:
                    response = await shared_client.post(url, json=payload, headers=headers, timeout=timeout)
                else:
                    async with httpx.AsyncClient(timeout=timeout) as client:
                        response = await client.post(url, json=payload, headers=headers)
            except httpx.HTTPError as exc:
                last_error = type(exc).__name__
                if attempt == 0:
                    await asyncio.sleep(0.1)
                    continue
                _record("upstream_error", last_error)
                return None
            if response.status_code in {408, 409, 425, 429, 500, 502, 503, 504} and attempt == 0:
                await asyncio.sleep(0.1)
                continue
            break
        if response is None:
            _record("upstream_error", last_error or "no_response")
            return None
        if response.status_code >= 400:
            _record("upstream_error", f"http_{response.status_code}")
            return None
        try:
            data = response.json()
        except ValueError:
            _record("parse_error", "bad_json")
            return None
        if not isinstance(data, dict):
            _record("parse_error", "non_object")
            return None
        usage = data.get("usage")
        usage_dict = usage if isinstance(usage, dict) else None
        metrics.record_llm_usage(settings.vision_model, usage_dict)
        if on_usage is not None:
            on_usage(settings.vision_model, usage_dict)
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = " ".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
        obj = model_cls.model_validate(_extract_json(content))
        _record("ok")
        return obj
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        _record("parse_error", type(exc).__name__)
        return None


async def parse_nutrition_label(
    image_bytes: bytes,
    mime_type: str,
    *,
    on_usage: Callable[[str, dict[str, Any] | None], None] | None = None,
) -> NutritionLabel | None:
    """营养表 OCR：模型只解析标签，折算由服务端按克数做。"""
    result = await _vision_json(
        NUTRITION_LABEL_PROMPT, image_bytes, mime_type, NutritionLabel, on_usage=on_usage, operation="ocr"
    )
    if not isinstance(result, NutritionLabel) or not result.is_label:
        return None
    if result.calories_kcal is None and result.energy_kj_per_100g is not None:
        result.calories_kcal = round(result.energy_kj_per_100g / 4.184, 1)
    if all(
        getattr(result, field) is None
        for field in ("calories_kcal", "protein_g", "carbs_g", "fat_g", "sodium_mg")
    ):
        return None
    return result


MEDICAL_RECORD_NOTICE = "没看清病例，请把病例拍正、拍全并保证光线充足，或手动填写病例。"
MEDICAL_RECORD_PROMPT = """你是病例照片文字提取助手。只读取照片里清晰可见的病例、出院小结、检查单或医生医嘱页，不诊断、不推测、不补充照片里没有的内容。
如果不是病例/检查单/医嘱，或看不清，返回 {"is_medical_record": false}。
只返回 JSON，不要解释：
{"is_medical_record": true,
 "record_text": "按病历原顺序提取与本次病例相关的文字，最多1200字；看不清处用省略号",
 "diagnoses": ["照片明确写出的确诊诊断或疾病名称，最多8项；没有就空数组；不要写排除、待查、家族史"],
 "doctor_advice": ["照片明确写出的饮食、生活方式或复诊医嘱，逐条；没有就空数组；只写饮食生活方式相关，不抄药物剂量"],
 "summary": "用不超过300字概括照片里明确写出的确诊诊断和与饮食相关的医嘱，不改写、不推断；没有就留空",
 "confidence": "low 或 medium 或 high"}
不要抄录姓名、身份证号、电话、地址等身份信息。不要抄录具体药物名称、剂量或用法；如果照片提到用药，只写「用药遵医嘱」。急症、用药和个体化治疗请以医生为准。"""


class MedicalRecordExtraction(BaseModel):
    is_medical_record: bool = True
    record_text: str = Field(default="", max_length=1500)
    diagnoses: list[str] = Field(default_factory=list, max_length=12)
    doctor_advice: list[str] = Field(default_factory=list, max_length=16)
    summary: str = Field(default="", max_length=500)
    confidence: Literal["low", "medium", "high"] = "medium"

    @field_validator("diagnoses", "doctor_advice")
    @classmethod
    def clean_medical_items(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            text = str(value).strip()
            if text and text not in cleaned:
                cleaned.append(text)
        return cleaned


async def extract_medical_record(
    image_bytes: bytes,
    mime_type: str,
    *,
    on_usage: Callable[[str, dict[str, Any] | None], None] | None = None,
) -> MedicalRecordExtraction | None:
    """病例照片 OCR：只提取诊断和饮食/生活医嘱，结果交用户核对，不自动保存。"""
    result = await _vision_json(
        MEDICAL_RECORD_PROMPT,
        image_bytes,
        mime_type,
        MedicalRecordExtraction,
        on_usage=on_usage,
        operation="medical_record",
    )
    if not isinstance(result, MedicalRecordExtraction) or not result.is_medical_record:
        return None
    if not (
        result.record_text.strip()
        or result.diagnoses
        or result.doctor_advice
        or result.summary.strip()
    ):
        return None
    return result


FRESHNESS_NOTICE = "没看清食材，请重拍或手动判断；AI 新鲜度仅供参考。"
FRESHNESS_PROMPT = """你是食材新鲜度识别助手。观察照片里的蔬菜或肉类，只判断可见外观，不保证食品安全，也不替代人的闻味、触摸和保质期检查。
只返回 JSON，不要解释：
{"is_food": true, "food_name": "食材名", "freshness_level": "fresh 或 slightly_stale 或 stale 或 spoiled 或 uncertain",
 "score": 0 到 100 的整数, "safe_to_eat": true 或 false, "remaining_days_min": 整数或 null, "remaining_days_max": 整数或 null,
 "advice": "一句食用建议", "storage_tip": "一句保存建议", "confidence": "low 或 medium 或 high"}
如果照片不是食材或看不清，返回 is_food=false。发现霉斑、腐烂、黏滑、严重变色等明显问题要判为 spoiled 并建议不要食用；有疑问时降低 confidence。"""


class FreshnessResult(BaseModel):
    is_food: bool = True
    food_name: str = Field(default="", max_length=60)
    freshness_level: Literal["fresh", "slightly_stale", "stale", "spoiled", "uncertain"] = "uncertain"
    score: int | None = Field(default=None, ge=0, le=100)
    safe_to_eat: bool | None = None
    remaining_days_min: int | None = Field(default=None, ge=0, le=365)
    remaining_days_max: int | None = Field(default=None, ge=0, le=365)
    advice: str = Field(default="", max_length=300)
    storage_tip: str = Field(default="", max_length=300)
    confidence: Literal["low", "medium", "high"] = "medium"


async def inspect_freshness(
    image_bytes: bytes,
    mime_type: str,
    *,
    on_usage: Callable[[str, dict[str, Any] | None], None] | None = None,
) -> FreshnessResult | None:
    result = await _vision_json(
        FRESHNESS_PROMPT, image_bytes, mime_type, FreshnessResult, on_usage=on_usage, operation="freshness"
    )
    if not isinstance(result, FreshnessResult) or not result.is_food or not result.food_name.strip():
        return None
    if result.safe_to_eat is None:
        result.safe_to_eat = result.freshness_level in {"fresh", "slightly_stale"}
    if result.freshness_level == "spoiled" and result.safe_to_eat:
        result.safe_to_eat = False
    return result
