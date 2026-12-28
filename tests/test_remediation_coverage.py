"""整改补测：覆盖新增/修改的工具、语音、视频、回退与错误分支，使 CI 覆盖率门禁真实通过。"""

from __future__ import annotations

from collections.abc import Generator
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app.database import get_session, init_db
from app.main import app
from app.models import Recipe, User
from app.routers import ws as ws_module
from app.services import agent as agent_module
from app.services import tools as tools_mod
from app.services import video_meal
from app.services import vision as vision_service
from app.services import voice_commands as vc
from app.services.food_nutrition import seed_food_nutrition
from app.services.tools import ToolError, execute_tool
from data.seed import seed_recipes


@pytest.fixture()
def env() -> Generator:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(engine)
    with Session(engine) as session:
        seed_recipes(session)
        seed_food_nutrition(session)
    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session
    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _profile_user(client: TestClient, name: str) -> tuple[dict[str, str], int]:
    res = client.post("/api/auth/register", json={"username": name, "password": "secret123"})
    assert res.status_code == 201, res.text
    token = res.json()["access_token"]
    headers = {"Authorization": "Bearer " + token}
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    profile = client.put(
        "/api/profile", headers=headers,
        json={
            "sex": "male", "age": 30, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "gain_muscle", "fitness_goals": ["gain_muscle"],
            "training_days_per_week": 4, "chronic_tags": ["hypertension"],
        },
    )
    assert profile.status_code == 200, profile.text
    return headers, int(res.json()["user"]["id"])


def test_tool_wrappers_cover_success_and_error_branches(env, monkeypatch) -> None:
    client, engine = env
    headers, uid = _profile_user(client, "工具覆盖")
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "medical"}
    ).status_code == 200
    monkeypatch.setattr(
        tools_mod.food_data_service,
        "search_food_data",
        lambda query, max_results=5: {"query": query, "count": 0, "results": []},
    )
    with Session(engine) as session:
        user = session.get(User, uid)
        assert user is not None
        assert execute_tool("lookup_nutrition", {"query": "鸡胸肉", "weight_g": 100}, current_user=user, session=session)["found"] is True
        remote_miss = execute_tool("lookup_nutrition", {"query": "不存在食材xyz", "weight_g": 100}, current_user=user, session=session)
        assert remote_miss["local_found"] is False and remote_miss["count"] == 0
        for bad in ({"query": "  "}, {"query": "鸡胸肉", "weight_g": 0}, {"query": "鸡胸肉", "weight_g": "abc"}):
            assert "error" in execute_tool("lookup_nutrition", bad, current_user=user, session=session)
        assert "error" in execute_tool("get_health_report", {"period": "month", "month": "2026-13"}, current_user=user, session=session)
        assert execute_tool("get_health_report", {"period": "month"}, current_user=user, session=session)["month"]
        assert "error" in execute_tool("get_health_report", {"period": "week", "date": "bad"}, current_user=user, session=session)
        assert execute_tool("get_health_report", {"period": "week"}, current_user=user, session=session)["start_date"]
        assert "error" in execute_tool("health_rules", {"action": "set_tags", "tags": ["感冒"]}, current_user=user, session=session)
        assert execute_tool("health_rules", {"action": "set_tags", "tags": []}, current_user=user, session=session)["chronic_tags"] == []
        assert execute_tool("health_rules", {"action": "rules"}, current_user=user, session=session)
        assert "error" in execute_tool("health_rules", {"action": "risk", "date": "bad"}, current_user=user, session=session)
        assert "days" in execute_tool("health_rules", {"action": "risk"}, current_user=user, session=session)
        assert execute_tool("get_day_targets", {"day_type": "training"}, current_user=user, session=session)["targets"]
        assert "error" in execute_tool("get_day_targets", {"day_type": "bad"}, current_user=user, session=session)
        for kwargs in (
            {"exercise_name": "", "duration_minutes": 30},
            {"exercise_name": "快走", "intensity": "bad", "duration_minutes": 30},
            {"exercise_name": "快走", "duration_minutes": "很久"},
            {"exercise_name": "快走", "duration_minutes": -1},
            {"exercise_name": "快走", "duration_minutes": 0},
            {"exercise_name": "快走", "calories_burned": "abc"},
            {"exercise_name": "快走", "calories_burned": -1},
            {"exercise_name": "快走", "calories_burned": 99999},
        ):
            with pytest.raises(ToolError):
                tools_mod.log_exercise(current_user=user, session=session, **kwargs)
        ok = tools_mod.log_exercise(current_user=user, session=session, exercise_name="快走", duration_minutes=30, intensity="medium")
        assert ok["calories_burned"] > 0
        ok2 = tools_mod.log_exercise(current_user=user, session=session, exercise_name="跑步", calories_burned=200)
        assert ok2["calories_burned"] == 200
        assert "error" in execute_tool("set_health_mode", {"mode": "bad"}, current_user=user, session=session)
        assert execute_tool("set_health_mode", {"mode": "medical"}, current_user=user, session=session)["profile"]
        # 未完善档案的用户走“无目标”错误分支
        res = client.post("/api/auth/register", json={"username": "工具空白", "password": "secret123"})
        blank = session.get(User, int(res.json()["user"]["id"]))
        assert blank is not None
        assert "error" in execute_tool("get_day_targets", {"day_type": "rest"}, current_user=blank, session=session)
        assert execute_tool("get_fitness_profile", {}, current_user=blank, session=session)


def test_fallback_sdd_intents_branches(env) -> None:
    client, engine = env
    headers, uid = _profile_user(client, "回退覆盖")
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "medical"}
    ).status_code == 200
    with Session(engine) as session:
        user = session.get(User, uid)
        assert user is not None
        for message in (
            "我晚上吃了一个苹果和250毫升纯牛奶", "记一下我喝了250毫升牛奶", "我今天蛋白质吃够了吗",
            "今天还能吃多少", "我上个月平均每天吃多少蛋白质", "2026-12 这个月热量怎么样",
            "这周吃得怎么样", "最近7天周报", "100克鸡胸肉有多少热量", "100克不存在食材xyz有多少热量",
            "我有高血压，帮我记一下", "我有痛风", "这周有没有超标", "周度风险复盘", "我能吃什么，红黑榜",
            "我跑步30分钟", "记一下快走40分钟", "力量训练消耗200千卡", "今天训练日该吃多少", "休息日热量目标是多少",
        ):
            answer = agent_module.fallback_chat(message, current_user=user, session=session)
            assert isinstance(answer, dict) and isinstance(answer.get("text"), str) and answer["text"], message
        # 没有慢病标签时的风险复盘/规则提示
        user.chronic_tags = []
        session.add(user)
        session.commit()
        assert "慢病标签" in agent_module.fallback_chat("有没有超标", current_user=user, session=session)["text"]
        assert "慢病标签" in agent_module.fallback_chat("糖尿病能吃什么", current_user=user, session=session)["text"]


def test_voice_helpers_and_read_script_branches(env) -> None:
    client, engine = env
    _, uid = _profile_user(client, "语音覆盖")
    with Session(engine) as session:
        user = session.get(User, uid)
        assert user is not None
        assert vc._cn_number("半") == 0.5 and vc._cn_number("十二") == 12 and vc._cn_number("abc") is None
        assert vc._cn_number("两") == 2 and vc._cn_number("二十") == 20 and vc._cn_number("") is None
        assert vc._infer_meal_type("午饭") == "lunch" and vc._infer_meal_type("夜宵") == "snack"
        assert vc._unit_grams("克", 100) == 1 and vc._unit_grams("未知", 80) == 80
        recipe = session.exec(select(Recipe).where(Recipe.title == "番茄炒蛋")).one()
        assert vc._recipe_grams_per_serving(recipe) > 0
        for message in ("", "今天天气不错", "我吃了200克不存在食材xyz", "我吃了20份番茄炒蛋", "我吃了一个番茄炒蛋和鸡蛋两个"):
            result = vc.parse_meal_text(message, session=session, user=user)
            assert result is None or isinstance(result["items"], list)
        assert vc.parse_progress_question("苹果的热量是多少", current_user=user, session=session) is None
        assert vc.parse_progress_question("上个月平均蛋白质", current_user=user, session=session) is None
        assert vc.parse_progress_question("今天蛋白质吃够了吗", current_user=user, session=session)
        assert vc.parse_progress_question("今天还能吃多少", current_user=user, session=session)
        assert vc.parse_progress_question("昨天热量吃够了吗", current_user=user, session=session)
        assert vc.parse_progress_question("今日进度", current_user=user, session=session)
        assert vc.read_request_meal_type("把今天的早餐读给我听") == "breakfast"
        assert vc.read_request_meal_type("把今天的午餐读给我听") == "lunch"
        assert vc.read_request_meal_type("把今天的晚餐读给我听") == "dinner"
        assert vc.read_request_meal_type("今天天气") is None
        script = vc.build_read_script(current_user=user, session=session, meal_type="breakfast")
        assert isinstance(script, dict) and script.get("items")
        bad_parsed = {"meal_type": "lunch", "meal_type_label": "午餐", "items": [{"recipe_id": 999999, "meal_type": "lunch"}], "unknown": []}
        no_log = vc.log_parse_result(current_user=user, session=session, parsed=bad_parsed)
        assert no_log["matched"] is False
        parsed = vc.parse_meal_text("我吃了一个苹果", session=session, user=user)
        assert parsed is not None
        logged = vc.log_parse_result(current_user=user, session=session, parsed=parsed)
        assert logged["matched"] is True
        assert vc._progress_sentence({}) == ""


def _fake_video_tool(name: str) -> str:
    """单元测试不依赖宿主是否安装 ffmpeg/ffprobe；子进程由各用例自行打桩。"""
    return f"/fake/bin/{name}"


def test_video_error_and_partial_branches(monkeypatch, tmp_path) -> None:
    path = tmp_path / "x.mp4"
    path.write_bytes(b"x")
    monkeypatch.setattr(video_meal, "_binary", _fake_video_tool)
    def timeout_run(*args, **kwargs):
        raise video_meal.subprocess.TimeoutExpired(cmd="ffmpeg", timeout=1)
    monkeypatch.setattr(video_meal.subprocess, "run", timeout_run)
    with pytest.raises(video_meal.VideoMealError):
        video_meal._probe_duration(path)
    assert video_meal._average_hash(path) == 0
    with pytest.raises(video_meal.VideoMealError):
        video_meal._check_video_size(path)


def test_video_binary_missing_raises(monkeypatch) -> None:
    monkeypatch.setattr(video_meal.shutil, "which", lambda name: None)
    with pytest.raises(video_meal.VideoMealError):
        video_meal._binary("ffmpeg")


def test_ws_branch_errors_and_rate_limit(env, monkeypatch) -> None:
    client, engine = env
    # WS 入口的 _user_from_token 使用模块级 engine；显式指向本用例内存库，避免依赖全局连接/执行顺序。
    monkeypatch.setattr(ws_module, "engine", engine)
    _, uid = _profile_user(client, "WS覆盖")
    res = client.post("/api/auth/login", json={"username": "WS覆盖", "password": "secret123"})
    token = res.json()["access_token"]
    with client.websocket_connect("/ws/voice?token=" + token) as ws:
        ws.send_text("not-json")
        first = ws.receive_json()
        assert first["type"] == "error" and first["code"] == "bad_json"
        # JSON 但不是对象
        ws.send_json(["not", "object"])
        assert ws.receive_json()["type"] == "error"
        # 空文本 / 过长文本 / 未知类型 / 无效音频
        ws.send_json({"type": "text", "text": ""})
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "text", "text": "长" * 801})
        assert "太长" in ws.receive_json()["message"]
        ws.send_json({"type": "audio", "audio_base64": "!!!!", "mime_type": "audio/wav"})
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "audio", "audio_base64": "AAAA", "mime_type": "audio/mp3"})
        assert "WAV" in ws.receive_json()["message"]
        ws.send_json({"type": "unknown"})
        assert "type 只支持" in ws.receive_json()["message"]
        # 30 条以上非 ping 消息触发消息级限流（空文本也计数，覆盖限流分支）。
        for _ in range(40):
            ws.send_json({"type": "text", "text": ""})
            last = ws.receive_json()
        assert last["code"] == "rate_limited"
    # 并发连接上限
    ws_module_conn = __import__("app.routers.ws", fromlist=["VOICE_WS_ACTIVE"])
    ws_module_conn.VOICE_WS_ACTIVE[uid] = ws_module_conn.MAX_WS_PER_USER
    try:
        with client.websocket_connect("/ws/voice?token=" + token) as ws:
            msg = ws.receive_json()
            assert msg["code"] == "too_many_connections"
    finally:
        ws_module_conn.VOICE_WS_ACTIVE.pop(uid, None)


class _FakeVisionClient:
    def __init__(self, response=None, exc=None):
        self.response = response
        self.exc = exc
        self.calls = 0

    async def post(self, *args, **kwargs):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.response


def test_vision_json_branches_and_parse_guards(monkeypatch) -> None:
    import anyio
    import httpx

    from app.services.vision import (
        FreshnessResult,
        NutritionLabel,
        _vision_json,
        inspect_freshness,
        parse_nutrition_label,
    )

    class Resp:
        def __init__(self, status_code=200, data=None, bad_json=False):
            self.status_code = status_code
            self._data = data
            self._bad_json = bad_json

        def json(self):
            if self._bad_json:
                raise ValueError("bad json")
            return self._data

    label_json = '{"is_label": true, "food_name": "燕麦片", "calories_kcal": 377, "protein_g": 13.2}'
    monkeypatch.setattr(vision_service.settings, "vision_api_key", "test-key")
    monkeypatch.setattr(vision_service, "get_shared_http_client", lambda: _FakeVisionClient(Resp(500)))
    assert anyio.run(lambda: _vision_json("p", b"x", "image/jpeg", NutritionLabel)) is None
    monkeypatch.setattr(vision_service, "get_shared_http_client", lambda: _FakeVisionClient(Resp(200, {"usage": "not-dict", "choices": [{"message": {"content": [{"text": label_json}]}}]})))
    got = anyio.run(lambda: _vision_json("p", b"x", "image/jpeg", NutritionLabel, timeout=5))
    assert got is not None and got.food_name == "燕麦片"
    monkeypatch.setattr(vision_service, "get_shared_http_client", lambda: _FakeVisionClient(Resp(200, ["not-dict"])))
    assert anyio.run(lambda: _vision_json("p", b"x", "image/jpeg", NutritionLabel)) is None
    monkeypatch.setattr(vision_service, "get_shared_http_client", lambda: _FakeVisionClient(Resp(200, {"choices": []})))
    assert anyio.run(lambda: _vision_json("p", b"x", "image/jpeg", NutritionLabel)) is None
    monkeypatch.setattr(vision_service, "get_shared_http_client", lambda: _FakeVisionClient(exc=httpx.ConnectError("x")))
    assert anyio.run(lambda: _vision_json("p", b"x", "image/jpeg", NutritionLabel)) is None
    # 没有共享客户端时创建 ephemeral AsyncClient（用 mock transport 覆盖上下文路径）
    class _DummyAsyncClient:
        def __init__(self, *a, **k):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False
        async def post(self, *a, **k):
            return Resp(200, {"choices": [{"message": {"content": label_json}}]})
    monkeypatch.setattr(vision_service, "get_shared_http_client", lambda: None)
    monkeypatch.setattr(vision_service.httpx, "AsyncClient", _DummyAsyncClient)
    assert anyio.run(lambda: _vision_json("p", b"x", "image/jpeg", NutritionLabel)) is not None
    # parse_nutrition_label / inspect_freshness 的 None、无标签、全空、能量换算、变质等分支
    async def run_parse(result):
        async def fake(*a, **k):
            return result
        monkeypatch.setattr(vision_service, "_vision_json", fake)
        return await parse_nutrition_label(b"x", "image/jpeg")
    assert anyio.run(lambda: run_parse(None)) is None
    assert anyio.run(lambda: run_parse(NutritionLabel(is_label=False))) is None
    assert anyio.run(lambda: run_parse(NutritionLabel(is_label=True))) is None
    kcal = anyio.run(lambda: run_parse(NutritionLabel(is_label=True, energy_kj_per_100g=418.4)))
    assert kcal is not None and kcal.calories_kcal == 100.0
    full = anyio.run(lambda: run_parse(NutritionLabel(is_label=True, calories_kcal=100)))
    assert full is not None

    async def fresh(result):
        async def fake(*a, **k):
            return result
        monkeypatch.setattr(vision_service, "_vision_json", fake)
        return await inspect_freshness(b"x", "image/jpeg")

    assert anyio.run(lambda: fresh(None)) is None
    assert anyio.run(lambda: fresh(FreshnessResult(is_food=False))) is None
    assert anyio.run(lambda: fresh(FreshnessResult(is_food=True, food_name=" "))) is None
    stale = anyio.run(lambda: fresh(FreshnessResult(is_food=True, food_name="菜", freshness_level="spoiled", safe_to_eat=True)))
    assert stale is not None and stale.safe_to_eat is False
    default = anyio.run(lambda: fresh(FreshnessResult(is_food=True, food_name="菜", freshness_level="stale")))
    assert default is not None and default.safe_to_eat is False


def test_vision_retries_metrics_and_video_usage_recorded_when_later_fails(env, monkeypatch) -> None:
    import anyio
    from sqlmodel import select

    from app.models import AIUsageRecord
    from app.routers import vision as vision_router
    from app.services.metrics import metrics, prometheus_text
    from app.services.video_meal import VideoMealError
    from app.services.vision import NutritionLabel, _vision_json

    class _SeqClient:
        def __init__(self):
            self.calls = 0
        async def post(self, *a, **k):
            self.calls += 1
            if self.calls == 1:
                return SimpleNamespace(status_code=503, json=lambda: {})
            return SimpleNamespace(status_code=200, json=lambda: {
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                "choices": [{"message": {"content": '{"is_label":true,"food_name":"燕麦片","calories_kcal":100}'}}],
            })

    metrics.reset()
    client = _SeqClient()
    monkeypatch.setattr(vision_service.settings, "vision_api_key", "test-key")
    monkeypatch.setattr(vision_service, "get_shared_http_client", lambda: client)
    got = anyio.run(lambda: _vision_json("p", b"x", "image/jpeg", NutritionLabel, operation="ocr"))
    assert got is not None and got.food_name == "燕麦片" and client.calls == 2
    snap = metrics.snapshot()["vision"]
    assert snap["calls"].get("ocr:ok") == 1
    assert snap["avg_ms"] is not None
    class _FailClient:
        async def post(self, *a, **k):
            return SimpleNamespace(status_code=503, json=lambda: {})
    monkeypatch.setattr(vision_service, "get_shared_http_client", lambda: _FailClient())
    assert anyio.run(lambda: _vision_json("p", b"x", "image/jpeg", NutritionLabel, operation="ocr")) is None
    snap = metrics.snapshot()["vision"]
    assert snap["failures"].get("ocr:http_503") == 1
    assert "fridgechef_vision_calls_total" in prometheus_text(metrics.snapshot())
    assert "fridgechef_vision_failures_total" in prometheus_text(metrics.snapshot())

    client_obj, engine = env
    headers, uid = _profile_user(client_obj, "逐帧记账")
    async def fake_video(data: bytes, filename: str, *, on_usage=None):
        assert on_usage is not None
        on_usage("fake-vision", {"prompt_tokens": 3, "completion_tokens": 2})
        raise VideoMealError("视频处理中途失败")
    monkeypatch.setattr(vision_router, "process_video_meal", fake_video)
    files = {"video": ("meal.mp4", b"\x00\x00\x00\x18ftypmp42 fake", "video/mp4")}
    res = client_obj.post("/api/vision/video-meal", headers=headers, files=files, data={"meal_type": "lunch"})
    assert res.status_code == 400
    with Session(engine) as session:
        rows = session.exec(
            select(AIUsageRecord).where(
                AIUsageRecord.user_id == uid, AIUsageRecord.operation == "vision_video_meal"
            )
        ).all()
        assert len(rows) == 1 and rows[0].total_tokens == 5


def test_tool_schema_validation_helpers_direct(monkeypatch, tmp_path) -> None:
    from app.services.tools import _validate_tool_arguments, _validate_tool_value

    assert _validate_tool_value(1, {"type": ["integer", "null"]}, "x") is None
    assert _validate_tool_value(True, {"type": "integer"}, "x")
    assert _validate_tool_value(1.5, {"type": "number"}, "x") is None
    assert _validate_tool_value("a", {"type": "string"}, "x") is None
    assert _validate_tool_value(True, {"type": "boolean"}, "x") is None
    assert _validate_tool_value([], {"type": "array"}, "x") is None
    assert _validate_tool_value({}, {"type": "object"}, "x") is None
    assert _validate_tool_value("x", {"type": "weird"}, "x") is None
    assert _validate_tool_value("x", {"enum": ["a", "b"]}, "x")
    assert _validate_tool_value(0, {"type": "number", "minimum": 1}, "x")
    assert _validate_tool_value(10, {"type": "number", "maximum": 5}, "x")
    assert _validate_tool_value("", {"type": "string", "minLength": 2}, "x")
    assert _validate_tool_value("abc", {"type": "string", "maxLength": 2}, "x")
    assert _validate_tool_value([1, "x"], {"type": "array", "items": {"type": "string"}}, "x")
    assert _validate_tool_value({}, {"type": "object", "required": ["a"], "properties": {"a": {"type": "string"}}}, "x")
    assert _validate_tool_value({"a": 1}, {"type": "object", "properties": {"a": {"type": "string"}}}, "x")
    assert _validate_tool_value({"a": "ok"}, {"type": "object", "properties": {"a": {"type": "string"}}}, "x") is None
    assert _validate_tool_arguments("no_such_tool", {}) is None
    assert _validate_tool_arguments("lookup_nutrition", {})
    path = tmp_path / "x.mp4"
    path.write_bytes(b"x")
    monkeypatch.setattr(video_meal, "_binary", _fake_video_tool)
    # 正常返回但没有画面流
    monkeypatch.setattr(video_meal.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout='{"streams":[]}'))
    with pytest.raises(video_meal.VideoMealError):
        video_meal._check_video_size(path)
    monkeypatch.setattr(video_meal.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout='{"streams":[{"width":99999,"height":99999}]}'))
    with pytest.raises(video_meal.VideoMealError):
        video_meal._check_video_size(path)
    monkeypatch.setattr(video_meal.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1, stdout=""))
    with pytest.raises(video_meal.VideoMealError):
        video_meal._check_video_size(path)
