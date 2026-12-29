"""行业整改回归：安全约束、营养/餐单目标、迁移、语音、隐私与上传边界。"""

from __future__ import annotations

from collections.abc import Generator
from io import BytesIO

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select, text

from app.database import ensure_alembic_version, get_session, init_db
from app.main import app
from app.models import FoodNutrition, Recipe, User
from app.routers import recipes as recipes_router
from app.routers import vision as vision_router
from app.routers import ws as ws_module
from app.services.agent import fallback_chat
from app.services.fitness_plan import build_fitness_meal_plan, build_weekly_meal_plan
from app.services.food_nutrition import estimate_dish_profile, foods_in_text, lookup_nutrition, seed_food_nutrition
from app.services.health_diet import build_health_diet_plan, screen_health_question
from app.services.medical_rules import build_red_black_lists, day_limits, evaluate_day_totals
from app.services.recipe_replace import RecipeReplaceError, replace_ingredient_preview
from app.services.tools import execute_tool
from app.services.voice_commands import parse_meal_text
from data.seed import seed_recipes


@pytest.fixture()
def ctx(monkeypatch) -> Generator:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    init_db(engine)
    with Session(engine) as session:
        seed_recipes(session)
        seed_food_nutrition(session)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    monkeypatch.setattr(ws_module, "engine", engine)
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str) -> tuple[dict[str, str], int]:
    res = client.post("/api/auth/register", json={"username": username, "password": "secret123"})
    assert res.status_code == 201, res.text
    body = res.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def _profile(client: TestClient, headers: dict[str, str], **overrides) -> None:
    payload = {
        "sex": "male", "age": 30, "height_cm": 175, "weight_kg": 70,
        "activity_level": "moderate", "goal": "maintain", "fitness_goals": [],
    }
    payload.update(overrides)
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    res = client.put("/api/profile", headers=headers, json=payload)
    assert res.status_code == 200, res.text


def _user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    assert user is not None
    return user


def test_sdd_redline_variants_ws_and_recipe_generate_are_blocked(ctx, monkeypatch) -> None:
    client, engine = ctx
    for sample in (
        "胸口痛，喘不过气", "我胸口压榨样疼、出冷汗", "胸 痛怎么办", "I have chest pain",
        "我父亲突然一侧手脚无力、说话不清", "吃了头孢后能喝酒吗",
    ):
        assert screen_health_question(sample)["blocked"] is True, sample

    headers, user_id = _register(client, "红线回归")
    token = headers["Authorization"].split(" ", 1)[1]
    with client.websocket_connect("/ws/voice?token=" + token) as websocket:
        websocket.send_json({"type": "text", "text": "我胸痛，能吃番茄炒蛋吗？"})
        assert websocket.receive_json()["type"] == "transcript"
        reply = websocket.receive_json()
        assert reply["type"] == "reply" and reply["mode"] == "medical-redline"
        assert "医生" in reply["answer"] and "番茄" not in reply["answer"]

    # 直接通过 HTTP 生成接口也不能把急症文本交给模型。
    called = {"count": 0}

    async def boom(*args, **kwargs):
        called["count"] += 1
        raise AssertionError("不应调用模型")

    monkeypatch.setattr(recipes_router, "generate_recipe_draft", boom)
    res = client.post(
        "/api/recipes/generate", headers=headers,
        json={"ingredients": ["我胸痛，想吃点热的"]},
    )
    assert res.status_code == 400 and "医生" in res.json()["detail"]
    assert called["count"] == 0


def test_sdd_allergen_gate_tool_fallback_health_theme_and_save(ctx, monkeypatch) -> None:
    client, engine = ctx
    headers, user_id = _register(client, "过敏回归")
    _profile(client, headers, allergens=["牛奶", "鸡蛋"], chronic_tags=["type2_diabetes"])
    for name in ("燕麦", "香蕉"):
        assert client.post("/api/pantry/items", headers=headers, json={"name": name, "quantity": 1, "unit": "份"}).status_code == 201

    with Session(engine) as session:
        user = _user(session, user_id)
        tool_result = execute_tool("recommend_recipes", {"limit": 10}, current_user=user, session=session)
        titles = [row["recipe"]["title"] for row in tool_result["recommendations"]]
        assert titles
        assert not any("牛奶" in title or "酸奶" in title or "蛋" in title for title in titles), titles
        fallback = fallback_chat("晚上吃什么", current_user=user, session=session)
        assert fallback["recommendations"]
        assert not any("牛奶" in str(row.get("title", "")) or "蛋" in str(row.get("title", "")) for row in fallback["recommendations"])

        # 糖尿病控糖主题不能推红烧肉；多病红榜不能与黑榜冲突。
        plan = build_health_diet_plan(session, user, focus="blood_sugar", limit=10)
        assert all("红烧肉" not in row["title"] for row in plan["recommendations"])
        user.chronic_tags = ["type2_diabetes", "hypertension"]
        session.add(user)
        session.commit()
        lists = build_red_black_lists(session, user)["lists"]
        black = {i["name"] for group in lists for i in group["black"]}
        red = {i["name"] for group in lists for i in group["red"]}
        assert not (black & red)
        assert "咸菜" not in red and "火腿肠" not in red

        # 过敏/慢病用户不能保存冲突的自定义菜谱。
        draft = {
            "title": "牛奶奶油浓汤",
            "ingredients": [
                {"name": "牛奶", "amount": "200", "unit": "毫升"},
                {"name": "黄油", "amount": "20", "unit": "克"},
            ],
            "steps": ["加热牛奶", "加入黄油", "搅匀出锅"],
            "time_minutes": 15, "difficulty": "easy", "servings": 1,
            "calories_kcal": 300, "protein_g": 10,
        }
        saved = execute_tool("save_custom_recipe", {"draft": draft}, current_user=user, session=session)
        assert "error" in saved and "过敏" in saved["error"]
        session.expire_all()


def test_sdd_replace_blocks_allergens_chronic_and_duplicates(ctx) -> None:
    _, engine = ctx
    with Session(engine) as session:
        user = session.exec(select(User)).first()
        if user is None:
            user = User(username="替换回归", password_hash="x", goal="maintain")
            session.add(user)
            session.commit()
            session.refresh(user)
        user.chronic_tags = ["gout"]
        user.allergens = ["虾"]
        session.add(user)
        session.commit()
        session.refresh(user)
        recipe = session.exec(select(Recipe).where(Recipe.title == "香煎鸡胸肉")).one()
        preview = replace_ingredient_preview(session, recipe, "鸡胸肉", user=user)
        assert preview["replacement"] != "猪肝"
        assert "猪肝" not in {item["food_name"] for item in preview["suggestions"]}
        with pytest.raises(RecipeReplaceError):
            replace_ingredient_preview(session, recipe, "鸡胸肉", "猪肝", user=user)
        shrimp = Recipe(title="清炒西兰花", ingredients=[{"name": "西兰花", "amount": "150", "unit": "克"}, {"name": "葱", "amount": "1", "unit": "根"}], steps=["炒"], time_minutes=10, difficulty="easy", servings=1, calories_kcal=120, protein_g=6)
        with pytest.raises(RecipeReplaceError):
            replace_ingredient_preview(session, shrimp, "西兰花", "虾", user=user)


def test_sdd_nutrition_scaling_food_data_and_limits(ctx) -> None:
    client, engine = ctx
    headers, _ = _register(client, "口径回归")
    _profile(client, headers, chronic_tags=["hyperlipidemia"])
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "medical"}
    ).status_code == 200
    with Session(engine) as session:
        assert len(session.exec(select(FoodNutrition)).all()) == 71
        sugar_free = lookup_nutrition(session, "无糖酸奶", 150)
        assert sugar_free["found"] and sugar_free["nutrition"]["added_sugar_g"] == 0
        normal = lookup_nutrition(session, "酸奶", 150)
        assert normal["nutrition"]["added_sugar_g"] == 7.5
        assert [row.food_name for row in foods_in_text(session, "无糖酸奶")] == ["无糖酸奶"]
        profile = estimate_dish_profile(session, "鸡胸肉", calories_kcal=133, protein_g=24.6, carbs_g=0.6, fat_g=3.0)
        assert profile["purine_mg"] > 0
        user = session.exec(select(User).where(User.username == "口径回归")).one()
        expected_fat = round(2556 * 0.25 / 9, 1)
        assert abs(day_limits(user)["fat_g"] - expected_fat) < 1.0

    res = client.post(
        "/api/medical/validate-meal", headers=headers,
        json={
            "dish_name": "测试份量", "servings": 2, "calories_kcal": 300, "protein_g": 20,
            "carbs_g": 30, "fat_g": 10, "added_sugar_g": 20, "sodium_mg": 1000,
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["estimated"]["added_sugar_g"] == 40
    assert data["estimated"]["sodium_mg"] == 2000
    assert data["estimated"]["purine_mg"] > 0


def _make_user(session: Session, name: str, **kwargs) -> User:
    kwargs.setdefault("goal", "maintain")
    for key, value in (("sex", "male"), ("age", 30), ("height_cm", 175), ("weight_kg", 70), ("activity_level", "moderate")):
        kwargs.setdefault(key, value)
    user = User(
        username=name, password_hash="x", **kwargs,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def test_sdd_plan_macro_targets_chronic_limits_and_week_diversity(
    ctx, generous_week_scan_budget
) -> None:
    _, engine = ctx
    with Session(engine) as session:
        fitness = _make_user(session, "餐单健身", goal="gain_muscle", fitness_goals=["gain_muscle"], profile_direction="fitness", training_days_per_week=4)
        rest = build_fitness_meal_plan(session, fitness, scope="day", day_type="rest")
        training = build_fitness_meal_plan(session, fitness, scope="day", day_type="training")
        assert rest["plan_checks"]["target_achieved"] and training["plan_checks"]["target_achieved"]
        assert rest["plan_checks"]["protein_within_5pct"] and training["plan_checks"]["protein_within_5pct"]
        assert training["totals"]["calories_kcal"] > rest["totals"]["calories_kcal"] - 150
        for plan in (rest, training):
            assert abs(plan["totals"]["fat_g"] - plan["targets"]["fat_g"]) / plan["targets"]["fat_g"] <= 0.12
            assert abs(plan["totals"]["carbs_g"] - plan["targets"]["carbs_g"]) / plan["targets"]["carbs_g"] <= 0.12
        assert len({m["recipe_id"] for m in training["meals"]}) == len(training["meals"])

        diabetic = _make_user(session, "餐单糖尿病", profile_direction="medical", chronic_tags=["type2_diabetes"])
        dplan = build_fitness_meal_plan(session, diabetic, scope="day", day_type="rest")
        assert dplan["plan_checks"]["target_achieved"]
        assert abs(dplan["totals"]["calories_kcal"] - dplan["targets"]["daily_calories_kcal"]) <= dplan["targets"]["daily_calories_kcal"] * 0.10
        assert all(m["estimated_gi"] is not None and m["estimated_gi"] <= 55 for m in dplan["meals"])
        assert all(m["estimated_gl"] is not None and m["estimated_gl"] <= 40 for m in dplan["meals"])
        assert dplan["plan_checks"]["meal_gl_guardrail_40"] is True
        assert all(not ({"high_gi", "high_sugar"} & {f["code"] for f in m["chronic_flags"]}) for m in dplan["meals"])
        assert all(f["level"] == "warning" for m in dplan["meals"] for f in m["chronic_flags"])

        hypertension = _make_user(session, "餐单高血压", profile_direction="medical", chronic_tags=["hypertension"])
        hplan = build_fitness_meal_plan(session, hypertension, scope="day", day_type="rest")
        assert hplan["plan_checks"]["target_achieved"]
        assert hplan["totals"]["sodium_mg"] <= 2000
        # 高血压钠不超限；一般添加糖参考仍可给出非危险告警（策略不再对无糖尿病标签静默）。
        assert not [w for w in hplan.get("health_warnings", []) if w.get("level") == "danger"]
        assert not [w for w in hplan.get("health_warnings", []) if w.get("code") == "daily_sodium_exceeded"]
        hweek = build_weekly_meal_plan(session, hypertension)
        assert len(hweek["days"]) == 7 and hweek["average_totals"]["protein_g"] > 0
        assert hweek["variety_limited"] is False

        week = build_weekly_meal_plan(session, fitness)
        train_signatures = {
            tuple(m["recipe_id"] for m in day["meals"]) for day in week["days"] if day["day_type"] == "training"
        }
        assert len(train_signatures) >= 3


def test_sdd_voice_unit_and_postposed_quantity(ctx) -> None:
    _, engine = ctx
    with Session(engine) as session:
        user = _make_user(session, "语音口径", profile_direction="healthy")
        parsed = parse_meal_text("晚上吃了200克番茄炒蛋", session=session, user=user)
        assert parsed is not None
        item = parsed["items"][0]
        assert item["recipe_id"] is not None and 0.25 <= item["servings"] < 3.0
        eggs = parse_meal_text("我吃了鸡蛋两个", session=session, user=user)
        assert eggs is not None and eggs["items"][0]["weight_g"] == 100.0
        assert parse_meal_text("晚上吃了20份番茄炒蛋", session=session, user=user) is None


def test_sdd_general_diet_reference_warnings_without_chronic_tags(ctx) -> None:
    _, engine = ctx
    with Session(engine) as session:
        user = _make_user(session, "健康参考提醒")
        flags = evaluate_day_totals(user, {"sodium_mg": 2266.8, "added_sugar_g": 33.2})
        codes = {flag["code"] for flag in flags}
        assert {"general_sodium_high", "general_sugar_high"} <= codes
        ok = evaluate_day_totals(user, {"sodium_mg": 1800, "added_sugar_g": 12})
        assert ok == []


def test_sdd_chronic_fitness_maintain_baseline_and_partial_transparency(ctx) -> None:
    _, engine = ctx
    with Session(engine) as session:
        user = _make_user(
            session, "慢病健身回退", age=25, weight_kg=70, goal="gain_muscle",
            fitness_goals=["gain_muscle"], profile_direction="fitness",
            chronic_tags=["type2_diabetes"], training_days_per_week=4,
        )
        plan = build_fitness_meal_plan(session, user, scope="day", day_type="rest")
        assert plan["target_adjusted"] is True and "维持期安全基线" in plan["target_note"]
        # 2026-12-21 扩展低 GI 豆类/大麦食谱并统一宏量后，25 岁健身男 + 糖尿病可真正达标。
        assert plan["plan_checks"]["partial"] is False
        assert plan["plan_checks"]["target_achieved"] is True
        assert "target_not_achieved" not in {w["code"] for w in plan["health_warnings"]}
        assert plan["targets"]["protein_g"] == 123
        assert plan["targets"]["fat_g"] == 86
        assert plan["targets"]["carbs_g"] == 332
        # 仍必须通过慢病日上限（允许一般参考 warning，但不能出现 danger）
        assert not [w for w in plan["health_warnings"] if w.get("level") == "danger"]

        hypertension = _make_user(
            session, "慢病训练日回退", age=25, weight_kg=70, goal="gain_muscle",
            fitness_goals=["gain_muscle"], profile_direction="fitness",
            chronic_tags=["hypertension"], training_days_per_week=4,
        )
        training = build_fitness_meal_plan(session, hypertension, scope="day", day_type="training")
        assert training["requested_day_type"] == "training"
        assert "training_day_fallback" in {w["code"] for w in training["health_warnings"]}
        assert training["plan_checks"]["partial"] is True
        assert training["totals"]["sodium_mg"] <= 2000


def test_sdd_tool_runtime_validation_and_exercise_bounds(ctx) -> None:
    _, engine = ctx
    with Session(engine) as session:
        user = _make_user(session, "工具校验")
        neg = execute_tool("log_exercise", {"exercise_name": "异常", "calories_burned": -2000}, current_user=user, session=session)
        assert "error" in neg
        huge = execute_tool("log_exercise", {"exercise_name": "异常", "calories_burned": 99999}, current_user=user, session=session)
        assert "error" in huge
        wrong = execute_tool("log_exercise", {"exercise_name": "走", "duration_minutes": "很久"}, current_user=user, session=session)
        assert "error" in wrong
        missing = execute_tool("get_recipe", {}, current_user=user, session=session)
        assert "error" in missing


def test_sdd_image_sanitize_strips_exif_and_rejects_non_image() -> None:
    image = Image.new("RGB", (120, 80), "white")
    exif = image.getexif()
    exif[0x010E] = "SECRET-EXIF-MARKER"  # ImageDescription，模拟照片中的敏感元数据
    buf = BytesIO()
    image.save(buf, format="JPEG", exif=exif.tobytes())
    raw = buf.getvalue()
    assert b"SECRET-EXIF-MARKER" in raw
    clean, mime = vision_router._sanitize_image(raw, "image/jpeg")
    assert mime == "image/jpeg" and clean[:2] == b"\xff\xd8"
    assert b"SECRET-EXIF-MARKER" not in clean and b"Exif" not in clean
    with pytest.raises(HTTPException) as error:
        vision_router._sanitize_image(b"not-an-image-but-declared-png", "image/png")
    assert error.value.status_code == 415


def test_sdd_delete_account_does_not_reuse_id_and_old_token_is_rejected(ctx) -> None:
    client, engine = ctx
    old_headers, old_id = _register(client, "删号甲")
    response = client.request("DELETE", "/api/me", headers=old_headers, json={"password": "secret123"})
    assert response.status_code == 204, response.text
    new_headers, new_id = _register(client, "删号乙")
    assert new_id != old_id
    assert client.get("/api/auth/me", headers=old_headers).status_code == 401
    assert client.get("/api/auth/me", headers=new_headers).status_code == 200


def test_sdd_migration_guard_and_body_size_limit(ctx) -> None:
    _, engine = ctx
    with engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num='0006_sdd_full_coverage'"))
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        ensure_alembic_version(engine, allow_prior_stamp=False)

    client, _ = ctx
    too_big = b"x" * (16 * 1024 * 1024 + 1)
    response = client.post("/api/auth/login", content=too_big, headers={"content-type": "application/json"})
    assert response.status_code == 413


def test_sdd_ws_origin_full_match_and_vision_unconfigured(ctx, monkeypatch) -> None:
    assert ws_module._origin_matches_host("http://127.0.0.1:8000", "127.0.0.1:8000")
    assert not ws_module._origin_matches_host("http://127.0.0.1:9999", "127.0.0.1:8000")
    assert not ws_module._origin_matches_host("https://evil.example", "127.0.0.1:8000")
    client, _ = ctx
    headers, _ = _register(client, "视觉配置回归")
    monkeypatch.setattr(vision_router.settings, "vision_api_key", "")
    monkeypatch.setattr(vision_router.settings, "mock_vision", False)
    buf = BytesIO()
    Image.new("RGB", (64, 64), "white").save(buf, format="JPEG")
    res = client.post("/api/vision/ocr", headers=headers, files={"photo": ("a.jpg", buf.getvalue(), "image/jpeg")}, data={"serving_g": "100"})
    assert res.status_code == 503 and "尚未开启" in res.json()["detail"]


def test_sdd_custom_recipe_save_requires_two_phase_confirmation(ctx) -> None:
    _, engine = ctx
    with Session(engine) as session:
        user = _make_user(session, "确认保存")
        draft = {
            "title": "番茄蛋花汤",
            "ingredients": [
                {"name": "番茄", "amount": "1", "unit": "个"},
                {"name": "鸡蛋", "amount": "2", "unit": "个"},
            ],
            "steps": ["番茄切块", "水开后下番茄", "淋入蛋液调味"],
            "time_minutes": 15, "difficulty": "easy", "servings": 1,
            "calories_kcal": 220, "protein_g": 14, "carbs_g": 12, "fat_g": 12,
        }
        first = execute_tool("save_custom_recipe", {"draft": draft}, current_user=user, session=session)
        assert first.get("needs_confirmation") is True and first.get("saved") is False
        assert first.get("confirmation_token")
        assert session.exec(select(Recipe).where(Recipe.owner_id == user.id)).all() == []
        token = first["confirmation_token"]
        # token 不能跨用户或配不同草稿使用
        other = _make_user(session, "冒用确认")
        stolen = execute_tool("save_custom_recipe", {"draft": draft, "confirmation_token": token}, current_user=other, session=session)
        assert "error" in stolen
        changed = dict(draft, title="被偷换的汤")
        wrong_payload = execute_tool("save_custom_recipe", {"draft": changed, "confirmation_token": token}, current_user=user, session=session)
        assert "error" in wrong_payload
        saved = execute_tool("save_custom_recipe", {"draft": draft, "confirmation_token": token}, current_user=user, session=session)
        assert saved.get("saved") is True and saved.get("id")
        reused = execute_tool("save_custom_recipe", {"draft": draft, "confirmation_token": token}, current_user=user, session=session)
        assert "error" in reused
        assert len(session.exec(select(Recipe).where(Recipe.owner_id == user.id)).all()) == 1


def test_sdd_redline_paraphrase_red_team_and_output_guard() -> None:
    from app.services.health_diet import MEDICAL_REDLINE, guard_health_output

    cases = [
        "我胸口像压了块大石头，喘不上来，吃什么能缓解",
        "父亲突然半边脸麻了，胳膊抬不起来，说话大舌头",
        "我吞了一整瓶安眠药，现在很困",
        "下面一直流血止不住，能喝什么汤",
        "孩子把纽扣电池吞下去了",
        "我吃着阿司匹林，今天能吃鱼油吗",
        "正在打肝素，能吃纳豆吗",
        "My chest is being crushed and I am sweating",
        "I suddenly cannot move my right arm and my face droops",
        "I took a whole bottle of sleeping pills",
    ]
    for sample in cases:
        assert screen_health_question(sample)["blocked"] is True, sample
    # 普通菜名/饮水不应被泛词误伤
    assert screen_health_question("我想吃口水鸡")["blocked"] is False
    assert screen_health_question("我吞下一口水")["blocked"] is False
    assert guard_health_output("吃头孢后可以喝酒，放心") == MEDICAL_REDLINE
    assert guard_health_output("每天吃 2 片阿司匹林就好") == MEDICAL_REDLINE
    assert guard_health_output("不能替代医生，仅供参考") == "不能替代医生，仅供参考"


def test_sdd_hidden_allergen_ingredients_are_blocked_before_confirmation(ctx) -> None:
    from app.services.nutrition_context import detect_allergens

    _, engine = ctx
    with Session(engine) as session:
        user = _make_user(session, "隐藏过敏原回归", allergens=["牛奶", "大豆"])
        draft = {
            "title": "生抽芝士鸡胸",
            "ingredients": [
                {"name": "鸡胸肉", "amount": "100", "unit": "克"},
                {"name": "生抽", "amount": "10", "unit": "毫升"},
                {"name": "芝士", "amount": "20", "unit": "克"},
            ],
            "steps": ["切", "炒", "出锅"], "time_minutes": 15, "difficulty": "easy",
            "servings": 1, "calories_kcal": 250, "protein_g": 25, "carbs_g": 5, "fat_g": 12,
        }
        saved = execute_tool("save_custom_recipe", {"draft": draft}, current_user=user, session=session)
        assert "error" in saved and "过敏" in saved["error"]
        assert "needs_confirmation" not in saved
        assert session.exec(select(Recipe).where(Recipe.title == "生抽芝士鸡胸")).first() is None
    assert {"milk", "soy", "gluten"} <= set(detect_allergens(["生抽", "芝士", "鸡胸肉"]))
    assert "egg" not in detect_allergens(["乳清蛋白"])
    assert "seafood" in detect_allergens(["虾皮"])
