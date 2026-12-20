"""T-154 识图与拍照估算分支补充：无共享客户端、畸形响应与失败兜底。"""

import json

import anyio
import httpx
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.config import settings
from app.models import User
from app.services import vision
from app.services.vision import (
    DishRecognition,
    MealEstimate,
    estimate_meal_from_image,
    recognize_dish,
    recommend_from_image,
)
from data.seed import seed_recipes


class _FakeAsyncResponseClient:
    """模拟 httpx.AsyncClient 的上下文管理与 post，用于覆盖无共享客户端的兜底路径。"""

    response: httpx.Response | None = None
    calls: list[dict] = []
    init_kwargs: list[dict] = []

    def __init__(self, *args, **kwargs):
        self.init_kwargs = kwargs
        type(self).init_kwargs.append(kwargs)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, **kwargs):
        type(self).calls.append({"url": url, "kwargs": kwargs})
        assert type(self).response is not None
        return type(self).response


class _FakeSharedClient:
    def __init__(self, response=None, exc=None):
        self.response = response
        self.exc = exc
        self.calls: list[dict] = []

    async def post(self, url, **kwargs):
        self.calls.append({"url": url, "kwargs": kwargs})
        if self.exc is not None:
            raise self.exc
        return self.response


def _use_vision(monkeypatch, *, shared=None) -> None:
    monkeypatch.setattr(settings, "vision_api_key", "test-vision-key")
    monkeypatch.setattr(settings, "vision_model", "test-vision-model")
    monkeypatch.setattr(settings, "vision_base_url", "https://vision.example.test/v1/")
    monkeypatch.setattr(vision, "get_shared_http_client", lambda: shared)


def _completion(content, *, usage=None) -> httpx.Response:
    body: dict = {"choices": [{"message": {"content": content}}]}
    if usage is not None:
        body["usage"] = usage
    return httpx.Response(200, json=body)


def test_dish_recognition_cleans_blank_and_duplicate_ingredients() -> None:
    parsed = DishRecognition(
        main_ingredients=[" 番茄 ", "", "番茄", "  鸡蛋  "],
    )
    assert parsed.main_ingredients == ["番茄", "鸡蛋"]


def test_recognize_dish_without_key_returns_none(monkeypatch) -> None:
    monkeypatch.setattr(settings, "vision_api_key", "")
    assert anyio.run(lambda: recognize_dish(b"image", "image/png")) is None


def test_recognize_dish_uses_ephemeral_client_and_accepts_list_content(monkeypatch) -> None:
    _use_vision(monkeypatch)
    content = json.dumps(
        {"is_food": True, "kind": "dish", "dish_name": "番茄炒蛋", "main_ingredients": ["番茄"]}
    )
    _FakeAsyncResponseClient.response = httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": [{"type": "text", "text": content}, "ignored"]}}],
            "usage": {"prompt_tokens": 4, "completion_tokens": 2},
        },
    )
    _FakeAsyncResponseClient.calls = []
    monkeypatch.setattr(vision.httpx, "AsyncClient", _FakeAsyncResponseClient)

    usage: list[tuple[str, dict | None]] = []
    result = anyio.run(
        lambda: recognize_dish(b"image-bytes", "image/png", on_usage=lambda m, u: usage.append((m, u)))
    )
    assert result is not None and result.dish_name == "番茄炒蛋"
    assert result.main_ingredients == ["番茄"]
    assert usage == [("test-vision-model", {"prompt_tokens": 4, "completion_tokens": 2})]

    call = _FakeAsyncResponseClient.calls[0]
    assert call["url"] == "https://vision.example.test/v1/chat/completions"
    assert call["kwargs"]["headers"] == {"Authorization": "Bearer test-vision-key"}
    assert _FakeAsyncResponseClient.init_kwargs[-1]["timeout"] == settings.vision_timeout_seconds
    assert "data:image/png;base64," in call["kwargs"]["json"]["messages"][0]["content"][1]["image_url"]["url"]


def test_recognize_dish_shared_client_handles_usage_and_bad_payloads(monkeypatch) -> None:
    content = json.dumps({"is_food": True, "dish_name": "清蒸鲈鱼", "main_ingredients": ["鲈鱼"]})
    shared = _FakeSharedClient(_completion(content, usage={"prompt_tokens": 7}))
    _use_vision(monkeypatch, shared=shared)

    # 不传 on_usage、usage 为普通 dict：仍记录用量且不报错。
    result = anyio.run(lambda: recognize_dish(b"image", "image/jpeg"))
    assert result is not None and result.dish_name == "清蒸鲈鱼"
    assert shared.calls[0]["kwargs"]["timeout"] == settings.vision_timeout_seconds

    # HTTP 错误码 → 固定失败；data 不是对象 → 解析异常后返回 None。
    shared.response = httpx.Response(500, json={"error": "boom"})
    assert anyio.run(lambda: recognize_dish(b"image", "image/jpeg")) is None
    shared.response = httpx.Response(200, json=["not", "an", "object"])
    assert anyio.run(lambda: recognize_dish(b"image", "image/jpeg")) is None
    _use_vision(monkeypatch, shared=_FakeSharedClient(exc=httpx.ConnectError("offline")))
    assert anyio.run(lambda: recognize_dish(b"image", "image/jpeg")) is None


def test_recognize_dish_usage_non_dict_is_ignored(monkeypatch) -> None:
    content = json.dumps({"is_food": True, "dish_name": "", "main_ingredients": []})
    shared = _FakeSharedClient(_completion(content, usage="not-a-dict"))
    _use_vision(monkeypatch, shared=shared)
    recorded: list[tuple[str, dict | None]] = []
    result = anyio.run(
        lambda: recognize_dish(b"image", "image/webp", on_usage=lambda m, u: recorded.append((m, u)))
    )
    assert result is not None and result.is_food is True
    assert recorded == [("test-vision-model", None)]


def test_estimate_meal_without_key_and_with_ephemeral_client(monkeypatch) -> None:
    monkeypatch.setattr(settings, "vision_api_key", "")
    assert anyio.run(lambda: estimate_meal_from_image(b"image", "image/png")) is None

    _use_vision(monkeypatch)
    content = json.dumps(
        {"is_food": True, "dish_name": "鸡胸肉沙拉", "calories_kcal": 420, "protein_g": 35}
    )
    _FakeAsyncResponseClient.response = httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": [{"type": "text", "text": content}]}}],
            "usage": {"prompt_tokens": 6},
        },
    )
    _FakeAsyncResponseClient.calls = []
    monkeypatch.setattr(vision.httpx, "AsyncClient", _FakeAsyncResponseClient)

    usage: list[tuple[str, dict | None]] = []
    estimate = anyio.run(
        lambda: estimate_meal_from_image(b"image", "image/png", on_usage=lambda m, u: usage.append((m, u)))
    )
    assert estimate is not None and estimate.dish_name == "鸡胸肉沙拉"
    assert estimate.calories_kcal == 420
    # 估算接口没有给 carbs/fat 时保持 None，不凭空补 0。
    assert estimate.carbs_g is None and estimate.fat_g is None
    assert usage == [("test-vision-model", {"prompt_tokens": 6})]
    assert "data:image/png;base64," in _FakeAsyncResponseClient.calls[0]["kwargs"]["json"]["messages"][0]["content"][1]["image_url"]["url"]


def test_estimate_meal_shared_client_failure_paths(monkeypatch) -> None:
    _use_vision(monkeypatch, shared=_FakeSharedClient(httpx.Response(429, json={"detail": "slow"})))
    assert anyio.run(lambda: estimate_meal_from_image(b"image", "image/png")) is None

    _use_vision(monkeypatch, shared=_FakeSharedClient(httpx.Response(200, json={"unexpected": True})))
    assert anyio.run(lambda: estimate_meal_from_image(b"image", "image/png")) is None

    _use_vision(monkeypatch, shared=_FakeSharedClient(exc=httpx.ReadTimeout("timeout")))
    assert anyio.run(lambda: estimate_meal_from_image(b"image", "image/png")) is None

    content = json.dumps({"is_food": False})
    shared = _FakeSharedClient(_completion(content, usage="not-a-dict"))
    _use_vision(monkeypatch, shared=shared)
    result = anyio.run(lambda: estimate_meal_from_image(b"image", "image/png"))
    assert isinstance(result, MealEstimate) and result.is_food is False


def test_recommend_from_image_without_dish_name_uses_ingredient_message() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)
        user = User(username="识图无菜名", password_hash="x")
        session.add(user)
        session.commit()
        session.refresh(user)

        result = recommend_from_image(
            session,
            user,
            DishRecognition(is_food=True, dish_name="", main_ingredients=["番茄", "鸡蛋"]),
        )
    engine.dispose()
    assert result["recognized"] is True
    assert result["message"] == "识别到：主要食材：番茄、鸡蛋"
    assert result["dish_name"] == ""
    assert result["main_ingredients"] == ["番茄", "鸡蛋"]
    assert result["recommendations"]


def test_recommend_from_image_repairs_favorite_badge_even_if_not_first(monkeypatch) -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)
        user = User(username="识图徽章", password_hash="x")
        session.add(user)
        session.commit()
        session.refresh(user)
        recipes = session.exec(select(vision.Recipe).limit(2)).all()
        favorite_later = {"is_favorite": True, "recipe": recipes[1], "profile_fit": 0.0}
        general_first = {"is_favorite": False, "recipe": recipes[0], "profile_fit": 0.0}
        monkeypatch.setattr(
            vision, "recommend_recipes", lambda *args, **kwargs: [general_first, favorite_later]
        )
        result = recommend_from_image(
            session,
            user,
            DishRecognition(is_food=True, dish_name="某道菜", main_ingredients=["番茄"]),
        )
    engine.dispose()
    first, second = result["recommendations"]
    assert first["badge"] == "通用适配" and first["is_favorite"] is False
    assert second["badge"] == "你的收藏" and second["is_favorite"] is True
    assert result["favorite_match_count"] == 1
    assert "你的收藏已优先排在前面" in result["favorite_note"]
