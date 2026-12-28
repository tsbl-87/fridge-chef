"""覆盖率余量补测：慢病规则、食材替代、收藏画像、菜谱检索与估值的真实边界。

这些用例对应 2026-12-22 复评指出的“branch 85.00% 刚好过线、没有余量”。
全部使用内存 SQLite 或纯函数，不访问网络，不依赖本机服务。
"""

from __future__ import annotations

import socket
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import Favorite, MealLog, Recipe, User
from app.schemas import PantryItemUpdate, UsernameUpdate
from app.services import adaptive_tdee as adaptive_tdee
from app.services import ai_usage as au
from app.services import backup as backup
from app.services import diet_stats as ds
from app.services import favorite_profile as fp
from app.services import fitness as fitness
from app.services import fitness_plan as fitness_plan
from app.services import food_data as fd
from app.services import food_nutrition as fn
from app.services import health_diet as hd
from app.services import home_suggestions as hs
from app.services import medical_rules as mr
from app.services import nutrition_context as nc
from app.services import recipe_gen as rg
from app.services import recipe_rag as rag
from app.services import recipe_replace as rr
from app.services import recipe_research as rrsearch
from app.services import scheduler as scheduler
from app.services import tokens as tokens
from app.services import tracing as tracing
from app.services import web as web
from app.services import weekly_report as wr
from app.services.recipe_gen import RecipeDraft


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _user(session: Session, **overrides) -> User:
    values = {
        "username": "分支余量测试用户",
        "password_hash": "x",
        "profile_direction": "healthy",
        "goal": "maintain",
    }
    values.update(overrides)
    user = User(**values)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _meal(user_id: int, **overrides) -> MealLog:
    values = {
        "user_id": user_id,
        "dish_name": "测试餐",
        "eaten_at": datetime(2026, 12, 10, 12, 0, tzinfo=UTC),
        "calories_kcal": 100,
    }
    values.update(overrides)
    return MealLog(**values)


# ---------------------------------------------------------------------------
# medical_rules：空标签、朴素时间、高脂超限、风险 flag 计数与逐标签日上限
# ---------------------------------------------------------------------------


def test_normalize_chronic_tags_skips_blank_and_dedupes_aliases() -> None:
    assert mr.normalize_chronic_tags(["", "  ", None, "高血压", "hypertension", "2型糖尿病"]) == [
        "hypertension",
        "type2_diabetes",
    ]


def test_normalize_day_accepts_naive_datetime() -> None:
    assert mr._normalize_day(datetime(2026, 12, 10, 12, 0)) == date(2026, 12, 10)


@pytest.mark.parametrize(
    ("tag", "totals", "expected_code"),
    [
        ("type2_diabetes", {"added_sugar_g": 30}, "daily_sugar_exceeded"),
        ("gout", {"purine_mg": 500}, "daily_purine_exceeded"),
        ("hyperlipidemia", {"fat_g": 90}, "daily_fat_exceeded"),
    ],
)
def test_evaluate_day_totals_emits_each_chronic_daily_limit(tag, totals, expected_code) -> None:
    user = User(username="日上限边界", password_hash="x", chronic_tags=[tag])
    codes = [flag["code"] for flag in mr.evaluate_day_totals(user, totals)]
    assert expected_code in codes


def test_build_risk_review_hyperlipidemia_fat_exceeded_and_flag_count(db) -> None:
    user = _user(db, chronic_tags=["hyperlipidemia"], username="高脂复盘边界")
    day = date(2026, 12, 10)
    db.add(
        _meal(
            user.id,
            fat_g=70,
            risk_flags=[
                {"level": "warning", "code": "high_fat"},
                {"level": "info", "code": "ignored_info"},
                "not-a-dict",
            ],
        )
    )
    db.add(_meal(user.id, dish_name="无 flag 的一餐", risk_flags=None, eaten_at=datetime(2026, 12, 9, 12, 0, tzinfo=UTC)))
    db.commit()

    review = mr.build_risk_review(db, user, end_day=day)
    assert review["enabled"] is True
    assert review["exceeded_days"]["fat_g"] == 1
    row = next(item for item in review["days"] if item["date"] == day.isoformat())
    assert row["exceeded"] == ["fat_g"]
    assert row["warning_count"] == 1
    assert row["high_risk_codes"] == ["high_fat"]
    assert any("脂肪超过参考上限" in text for text in review["advice"])


def test_extreme_diet_warnings_without_targets_returns_empty(db) -> None:
    user = _user(db, username="无档案减脂", goal="lose_fat")
    assert mr.extreme_diet_warnings(db, user, date(2026, 12, 10)) == []


def test_extreme_diet_warnings_zero_bmr_returns_empty(db, monkeypatch) -> None:
    user = _user(db, username="零代谢减脂", goal="lose_fat")
    monkeypatch.setattr(mr, "targets_for_user", lambda _u: {"bmr": 0})
    assert mr.extreme_diet_warnings(db, user, date(2026, 12, 10)) == []


# ---------------------------------------------------------------------------
# food_nutrition：来源清单缺失、空库、空别名、重复别名、饮品“甜”兜底
# ---------------------------------------------------------------------------


def test_food_sources_read_error_falls_back_to_source_text(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(fn, "_FOOD_SOURCES_CACHE", None)
    monkeypatch.setenv(
        "FRIDGECHEF_FOOD_SOURCES_FILE", str(tmp_path / "missing_sources.json")
    )
    assert fn.evidence_level_for("鸡蛋", "USDA FoodData Central 代理") == "fdc_proxy"
    assert fn.evidence_level_for("鸡蛋", "本地估算") == "local_estimate"
    assert isinstance(fn._FOOD_SOURCES_CACHE, dict)


def test_catalog_rows_empty_database_is_not_cached(db, monkeypatch) -> None:
    monkeypatch.setattr(fn, "seed_food_nutrition", lambda _session: 0)
    assert fn.catalog_rows(db) == []
    assert "food_nutrition_catalog" not in db.info


def test_match_foods_skips_blank_alias_and_duplicate_row_entries(db) -> None:
    created = fn.seed_food_nutrition(
        db,
        [{
            "food_name": "双别名食材",
            "aliases": ["", "别名甲", "别名乙"],
            "food_group": "other",
            "calories_kcal": 10,
        }],
    )
    assert created == 1
    matches = fn.match_foods(db, "别名甲和别名乙")
    names = [row.food_name for row in matches]
    assert names.count("双别名食材") == 1


def test_estimate_dish_profile_sweet_drink_fallback_adds_sugar(db) -> None:
    fn.seed_food_nutrition(db)
    out = fn.estimate_dish_profile(db, "甜豆浆", calories_kcal=100, protein_g=3, food_groups=["drink"])
    assert out["added_sugar_g"] >= 12.0


# ---------------------------------------------------------------------------
# recipe_replace：目标缺失、未知替代、同物/重复替代、候选为空、无匹配项循环
# ---------------------------------------------------------------------------


def _egg_recipe(*extra_rows) -> Recipe:
    return Recipe(
        title="番茄炒蛋边界菜",
        servings=1,
        ingredients=[{"name": "鸡蛋", "amount": "100", "unit": "克"}, {"name": "番茄", "amount": "100", "unit": "克"}, *extra_rows],
        steps=["把鸡蛋炒熟"],
        calories_kcal=200,
        protein_g=15,
        carbs_g=5,
        fat_g=10,
    )


def test_replace_preview_rejects_unknown_target_and_unknown_replacement(db) -> None:
    fn.seed_food_nutrition(db)
    missing_target = Recipe(title="未知食材菜", ingredients=[{"name": "zzzz不存在食材", "amount": "100", "unit": "克"}], steps=[])
    with pytest.raises(rr.RecipeReplaceError, match="营养数据"):
        rr.replace_ingredient_preview(db, missing_target, "zzzz不存在食材")
    with pytest.raises(rr.RecipeReplaceError, match="没有找到替代食材"):
        rr.replace_ingredient_preview(db, _egg_recipe(), "鸡蛋", "zzzz不存在替代")
    with pytest.raises(rr.RecipeReplaceError, match="不能和原食材相同"):
        rr.replace_ingredient_preview(db, _egg_recipe(), "鸡蛋", "鸡蛋")
    with pytest.raises(rr.RecipeReplaceError, match="已经有"):
        rr.replace_ingredient_preview(db, _egg_recipe({"name": "牛奶", "amount": "50", "unit": "克"}), "鸡蛋", "牛奶")


def test_replace_preview_handles_empty_and_dangling_candidate_lists(db, monkeypatch) -> None:
    fn.seed_food_nutrition(db)
    monkeypatch.setattr(rr, "suggest_replacements", lambda *a, **k: {"candidates": []})
    with pytest.raises(rr.RecipeReplaceError, match="没有找到同类"):
        rr.replace_ingredient_preview(db, _egg_recipe(), "鸡蛋")
    monkeypatch.setattr(rr, "suggest_replacements", lambda *a, **k: {"candidates": [{"food_name": "不在库里的候选"}]})
    with pytest.raises(rr.RecipeReplaceError, match="不在营养库"):
        rr.replace_ingredient_preview(db, _egg_recipe(), "鸡蛋")


def test_apply_replacement_skips_non_matching_rows_before_matching(db) -> None:
    fn.seed_food_nutrition(db)
    target = fn.find_food(db, "鸡蛋")
    rep = fn.find_food(db, "牛奶")
    assert target is not None and rep is not None
    recipe = _egg_recipe()
    recipe.ingredients = ["bad", {"name": "别的食材"}, recipe.ingredients[0]]
    rows, new, old_grams = rr._apply_replacement(recipe, recipe.ingredients[2], target, rep)
    assert rows[2]["name"] == "牛奶" and old_grams == 100.0 and new["calories_kcal"] > 0


# ---------------------------------------------------------------------------
# favorite_profile：空白/重复词、缺失菜谱、非菜系标签、无菜系摘要、画像匹配空集
# ---------------------------------------------------------------------------


def test_favorite_profile_skips_dangling_and_handles_blank_and_non_cuisine_tags(db) -> None:
    user = _user(db, username="收藏画像边界")
    with_cuisine = Recipe(
        title="香辣鸡丁",
        flavor_tags=["香辣", "香辣", "", "  "],
        tags=["川菜", "高蛋白"],
        ingredients=["bad", {"name": "盐"}, {"name": "鸡蛋"}, {"name": "鸡蛋"}, {"name": "   "}],
        steps=["大火爆炒"],
        goal_tags=["gain_muscle"],
    )
    plain = Recipe(title="清蒸时蔬", flavor_tags=[], tags=["家常"], ingredients=[{"name": "西兰花"}], steps=["清蒸"], goal_tags=[])
    db.add(with_cuisine)
    db.add(plain)
    db.commit()
    db.refresh(with_cuisine)
    db.refresh(plain)
    db.add(Favorite(user_id=user.id, recipe_id=with_cuisine.id))
    db.add(Favorite(user_id=user.id, recipe_id=plain.id))
    db.add(Favorite(user_id=user.id, recipe_id=999999))
    db.commit()

    profile = fp.build_favorite_profile(db, user.id)
    assert profile["favorite_count"] == 2
    assert profile["favorite_ids"] == [with_cuisine.id, plain.id]
    assert profile["top_flavors"] == ["香辣"]
    assert profile["top_cuisines"] == ["川菜"]
    assert "菜系：川菜" in profile["summary"]
    assert "做法：" in profile["summary"]

    second = _user(db, username="无菜系收藏")
    db.add(Favorite(user_id=second.id, recipe_id=plain.id))
    db.commit()
    no_cuisine = fp.build_favorite_profile(db, second.id)
    assert no_cuisine["top_cuisines"] == []
    assert "菜系：" not in no_cuisine["summary"]


def test_favorite_profile_fit_handles_empty_match_sets(db) -> None:
    recipe = Recipe(title="香辣鸡丁", flavor_tags=["香辣"], tags=[], ingredients=[{"name": "鸡蛋"}], steps=["炒"])
    assert fp._overlap(["  ", ""], ["香辣"]) == 0.0
    assert fp.favorite_profile_fit(recipe, {"favorite_count": 1}) is None
    only_ingredient = fp.favorite_profile_fit(recipe, {"favorite_count": 1, "top_ingredients": ["鸡蛋"]})
    assert only_ingredient is not None and only_ingredient > 0
    only_flavor = fp.favorite_profile_fit(recipe, {"favorite_count": 1, "top_flavors": ["香辣"]})
    assert only_flavor is not None and only_flavor > 0
    assert fp.favorite_profile_fit(recipe, {"favorite_count": 1, "top_flavors": ["  "]}) == 0.0


# ---------------------------------------------------------------------------
# recipe_rag：对象/空白用料、空问题/空菜谱/top_k=0、命中但无步骤
# ---------------------------------------------------------------------------


def test_recipe_rag_ingredient_shapes_and_empty_retrieval() -> None:
    recipe = Recipe(
        title="边界菜",
        ingredients=[SimpleNamespace(name=" 鸡蛋 "), {"name": "番茄"}, {"name": "  "}, SimpleNamespace(name=None), "raw-string"],
        steps=[],
    )
    assert rag._ingredient_names(recipe) == ["鸡蛋", "番茄"]
    full = Recipe(id=1, title="番茄炒蛋", ingredients=[{"name": "番茄"}], steps=["炒熟"])
    assert rag.retrieve("   ", [full]) == []
    assert rag.retrieve("番茄", [full], top_k=0) == []
    assert rag.retrieve("番茄", []) == []


def test_recipe_rag_answer_without_steps_returns_explicit_note() -> None:
    recipe = Recipe(id=7, title="空气炒蛋", description="", ingredients=[], steps=[])
    answer = rag.answer_recipe_question("空气炒蛋", [recipe])
    assert answer["matched"] is True
    assert "没有记录步骤" in answer["answer"]
    assert answer["sources"] and answer["sources"][0]["recipe_id"] == 7


# ---------------------------------------------------------------------------
# recipe_gen：步骤图片地址清洗与非法协议/超长拒绝
# ---------------------------------------------------------------------------


def _draft_payload() -> dict:
    return {
        "title": "番茄鸡蛋盖饭",
        "description": "用候选食材做的快手家常饭",
        "ingredients": [
            {"name": "番茄", "amount": "2", "unit": "个"},
            {"name": "鸡蛋", "amount": "3", "unit": "个"},
        ],
        "steps": ["番茄切块，鸡蛋打散。", "先炒熟鸡蛋盛出。", "番茄炒出汁后倒回鸡蛋翻匀。"],
        "time_minutes": 15,
        "difficulty": "easy",
        "servings": 2,
        "calories_kcal": 280,
        "protein_g": 18.5,
        "carbs_g": 25,
        "fat_g": 12,
        "goal_tags": ["gain_muscle"],
    }


def test_recipe_draft_step_images_accepts_local_https_and_blank_values() -> None:
    payload = _draft_payload()
    payload["step_images"] = ["  /static/step1.png  ", "https://example.test/step2.png", "", "   "]
    draft = RecipeDraft.model_validate(payload)
    assert draft.step_images == ["/static/step1.png", "https://example.test/step2.png", "", ""]


@pytest.mark.parametrize("bad", ["ftp://example.test/a.png", "javascript:alert(1)", "/static/" + "a" * 600])
def test_recipe_draft_step_images_rejects_bad_urls(bad) -> None:
    payload = _draft_payload()
    payload["step_images"] = [bad]
    with pytest.raises(ValidationError, match="步骤图"):
        RecipeDraft.model_validate(payload)


# ---------------------------------------------------------------------------
# recipe_research：非烹饪噪声、小说噪声与不可用链接剔除
# ---------------------------------------------------------------------------


def test_recipe_research_filters_noise_rows(monkeypatch) -> None:
    rows = [
        {"url": "https://example.test/a", "title": "番茄炒蛋", "snippet": "家常做法步骤"},
        {"url": "https://example.test/b", "title": "随手记", "snippet": "今天天气"},
        {"url": "https://example.test/c", "title": "番茄炒蛋小说", "snippet": "做法"},
        {"url": "javascript:alert(1)", "title": "做法"},
        {"url": "https://example.test/d", "title": "", "snippet": "做法"},
        {"url": "http://example.test/e", "title": "番茄鸡蛋", "snippet": "详细菜谱"},
    ]
    monkeypatch.setattr(rrsearch, "search_web", lambda *a, **k: {"results": rows})
    found = rrsearch.search_recipe_references(ingredients=["番茄", "鸡蛋"])
    assert [item["url"] for item in found] == ["https://example.test/a", "http://example.test/e"]


# ---------------------------------------------------------------------------
# health_diet：主题别名/大小写、limit 参数上下界
# ---------------------------------------------------------------------------


def test_health_diet_normalize_focus_aliases_lowercase_and_rejection() -> None:
    assert hd.normalize_focus("控糖") == "blood_sugar"
    assert hd.normalize_focus("BLOOD_SUGAR") == "blood_sugar"
    assert hd.normalize_focus("   ") is None
    with pytest.raises(hd.HealthDietError):
        hd.normalize_focus("不存在的主题")


def test_health_diet_plan_rejects_limit_outside_range(db) -> None:
    user = _user(db, username="健康主题limit")
    for bad_limit in (0, 11):
        with pytest.raises(hd.HealthDietError, match="limit"):
            hd.build_health_diet_plan(db, user, limit=bad_limit)


# ---------------------------------------------------------------------------
# weekly_report：朴素时间、空菜名回退
# ---------------------------------------------------------------------------


def test_weekly_report_naive_datetime_is_treated_as_utc() -> None:
    converted = wr._as_utc(datetime(2026, 12, 10, 12, 0))
    expected = datetime(2026, 12, 10, 12, 0).astimezone(UTC)
    assert converted.tzinfo is UTC and converted == expected


def test_weekly_report_dish_name_fallbacks(db) -> None:
    recipe = Recipe(title="番茄炒蛋", ingredients=[], steps=[])
    db.add(recipe)
    db.commit()
    db.refresh(recipe)
    assert wr._dish_name(db, _meal(1, dish_name="", recipe_id=None)) == "未命名"
    assert wr._dish_name(db, _meal(1, dish_name="", recipe_id=999999)) == "未命名"
    assert wr._dish_name(db, _meal(1, dish_name="", recipe_id=recipe.id)) == "番茄炒蛋"


# ---------------------------------------------------------------------------
# food_data：共享客户端不可用时自建并关闭；营养上下文：空/非法慢病标签、异常目标
# ---------------------------------------------------------------------------


class _EmptyResp:
    status_code = 200

    def json(self):
        return {"foods": []}


def test_food_data_creates_and_closes_own_client_when_shared_missing(monkeypatch) -> None:
    created = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            self.closed = False
            created.append(self)

        def get(self, *args, **kwargs):
            return _EmptyResp()

        def close(self):
            self.closed = True

    monkeypatch.setattr(fd, "get_shared_web_client", lambda: None)
    monkeypatch.setattr(fd.httpx, "Client", FakeClient)
    result = fd.search_food_data("鸡蛋", api_key="test-key-not-real")
    assert result["count"] == 0 and len(created) == 1 and created[0].closed is True

    created.clear()

    class BrokenClient(FakeClient):
        def get(self, *args, **kwargs):
            raise fd.httpx.TimeoutException("timeout")

    monkeypatch.setattr(fd.httpx, "Client", BrokenClient)
    with pytest.raises(fd.FoodDataError, match="暂时连不上"):
        fd.search_food_data("鸡蛋", api_key="test-key-not-real")
    assert len(created) == 1 and created[0].closed is True


def test_nutrition_context_ignores_unknown_chronic_tags_and_bad_numeric_fields() -> None:
    ctx = nc.build_nutrition_context(User(username="未知慢病标签", password_hash="x", chronic_tags=["not-a-real-tag"]))
    assert "慢病饮食标签" not in ctx.prompt
    assert nc._clean_terms(["", "  ", "Milk", "milk", "牛奶"]) == ["Milk", "牛奶"]
    bad = SimpleNamespace(sex="male", age="abc", height_cm=175, weight_kg=70, activity_level="moderate")
    assert nc._targets_for_goal(bad, "maintain") is None


# ---------------------------------------------------------------------------
# 请求模型清洗、首页建议的 JSON 防护与规则兜底、饮食统计的风险汇总
# ---------------------------------------------------------------------------


def test_schema_validators_reject_whitespace_only_and_keep_optional_none() -> None:
    with pytest.raises(ValidationError, match="用户名不能为空"):
        UsernameUpdate(username="   ")
    assert PantryItemUpdate(name=None).name is None
    with pytest.raises(ValidationError, match="不能为空"):
        PantryItemUpdate(name="   ")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("```json\n{\"a\": 1}\n```", {"a": 1}),
        ("```\n{\"a\": 2}\n```", {"a": 2}),
        ("前言 {\"a\": 3} 后记", {"a": 3}),
        ("{\"a\": 4}", {"a": 4}),
    ],
)
def test_home_suggestion_json_parser_unwraps_fences_and_prose(text, expected) -> None:
    assert hs._parse_json_object(text) == expected


@pytest.mark.parametrize("text", ["", "没有对象", "} 前括号在后面的 {", "{not-json}"])
def test_home_suggestion_json_parser_returns_none_for_invalid(text) -> None:
    assert hs._parse_json_object(text) is None


def test_home_suggestion_ai_rejects_bad_items_and_keeps_rule_base(db) -> None:
    base = hs.build_home_suggestions(db, _user(db, username="首页AI校验边界"))
    good_chat = {"label": "今天吃什么", "prompt": "今天吃什么？推荐 3 道菜", "icon": "bowl"}
    good_plan = {"label": "安排今天的三餐", "prompt": "帮我安排今天的健康饮食计划", "icon": "bowl"}

    assert hs._apply_ai_suggestions(base, {"suggestions": [None, None, None]}) == base
    assert hs._apply_ai_suggestions(base, {"suggestions": [{**good_chat, "label": " "}, good_chat, good_chat]}) == base
    valid_chat = [good_chat, good_chat, good_chat]
    assert hs._apply_ai_suggestions(base, {"suggestions": valid_chat, "plan_suggestions": [None, None, None]}) == base
    assert hs._apply_ai_suggestions(
        base, {"suggestions": valid_chat, "plan_suggestions": [{**good_plan, "prompt": ""}, good_plan, good_plan]}
    ) == base

    applied = hs._apply_ai_suggestions(
        base,
        {
            "suggestions": valid_chat,
            "plan_suggestions": [good_plan, good_plan, good_plan],
            "rotating_copy": ["只有一句不足两条"],
        },
    )
    assert applied["ai_generated"] is True
    assert applied["suggestions"][0]["id"] == "ai-chat-0"
    assert len(applied["rotating_copy"]) >= 2


def test_home_suggestions_rule_base_supports_medical_direction(db) -> None:
    user = _user(db, username="医疗首页建议", profile_direction="medical")
    out = hs.build_home_suggestions(db, user)
    assert out["suggestions"][1]["label"] == "清淡怎么吃"
    assert any("医疗健康模式" in line for line in out["rotating_copy"])


def test_diet_stats_local_day_accepts_naive_datetime_and_simple_food_groups() -> None:
    assert ds.local_day(datetime(2026, 12, 10, 12, 0)) == date(2026, 12, 10)
    assert ds._simple_groups("苹果牛奶燕麦鸡蛋") == ["fruit", "dairy", "whole_grain", "protein"]
    assert ds._simple_groups("") == []


def test_diet_stats_collect_warnings_skips_non_dict_and_dedupes() -> None:
    first = _meal(
        1,
        id=1,
        dish_name=None,
        risk_flags=[
            None,
            "bad",
            {"code": "high_sodium", "tag": "hypertension", "level": "warning"},
            {"code": "high_sodium", "tag": "hypertension", "level": "danger"},
        ],
    )
    second = _meal(1, id=2, dish_name="第二餐", risk_flags=[{"code": "high_sodium", "tag": "hypertension"}])
    warnings = ds._collect_warnings([first, second])
    assert len(warnings) == 1
    assert warnings[0]["meal_id"] == 1 and warnings[0]["dish_name"] == "" and warnings[0]["level"] == "warning"


# ---------------------------------------------------------------------------
# 零散但真实存在的早返回/时间处理/输入清洗分支（训练日目标、tracing、价格表等）
# ---------------------------------------------------------------------------


def _fitness_user(db: Session, **overrides) -> User:
    values = {
        "username": "健身分支用户",
        "password_hash": "x",
        "sex": "male",
        "age": 25,
        "height_cm": 175,
        "weight_kg": 70,
        "activity_level": "moderate",
        "goal": "maintain",
        "fitness_goals": [],
        "profile_direction": "healthy",
    }
    values.update(overrides)
    return _user(db, **values)


def test_fitness_day_type_rejects_unknown_kind() -> None:
    user = User(
        username="未知训练日",
        password_hash="x",
        sex="male",
        age=25,
        height_cm=175,
        weight_kg=70,
        activity_level="moderate",
        goal="maintain",
        fitness_goals=[],
        profile_direction="healthy",
    )
    with pytest.raises(ValueError, match="day_type"):
        fitness.targets_for_day_type(user, "weekend")


def test_fitness_plan_early_returns_for_no_chronic_tags_and_missing_targets(db) -> None:
    user = _user(db, username="无慢病无档案")
    assert fitness_plan._recipe_blocked_for_user(db, user, None) is False
    with pytest.raises(fitness_plan.FitnessPlanError, match="先完善身体档案"):
        fitness_plan.build_weekly_meal_plan(db, user)


def test_medical_red_black_lists_include_hyperlipidemia(db) -> None:
    fn.seed_food_nutrition(db)
    user = _user(db, username="高脂红黑榜", chronic_tags=["hyperlipidemia"])
    out = mr.build_red_black_lists(db, user)
    assert out["enabled"] is True
    assert [row["tag"] for row in out["lists"]] == ["hyperlipidemia"]
    assert out["lists"][0]["red"] or out["lists"][0]["black"]


def test_home_suggestion_ai_skips_non_list_and_short_sections(db) -> None:
    base = hs.build_home_suggestions(db, _user(db, username="首页跳过非法段"))
    ignored = hs._apply_ai_suggestions(base, {"suggestions": "not-a-list", "plan_suggestions": "not-a-list"})
    assert ignored["suggestions"] == base["suggestions"]
    assert ignored["plan_suggestions"] == base["plan_suggestions"]

    good_chat = {"label": "今天吃什么", "prompt": "今天吃什么？推荐 3 道菜", "icon": "bowl"}
    only_chat = hs._apply_ai_suggestions(base, {"suggestions": [good_chat] * 3, "plan_suggestions": "not-a-list"})
    assert only_chat["suggestions"][0]["id"] == "ai-chat-0"
    assert only_chat["plan_suggestions"] == base["plan_suggestions"]


def test_recipe_research_and_recipe_gen_clean_names_dedupe() -> None:
    assert rrsearch._clean_names(["番茄", " 番茄 ", "", "  ", "鸡蛋"]) == ["番茄", "鸡蛋"]
    assert rg._clean_names(["番茄", " 番茄 ", "", "  ", "鸡蛋"]) == ["番茄", "鸡蛋"]


def test_misc_as_utc_helpers_treat_naive_datetimes_as_local_or_utc() -> None:
    assert adaptive_tdee._as_utc(datetime(2026, 12, 10, 12, 0)).tzinfo is UTC
    assert scheduler._as_utc(datetime(2026, 12, 10, 12, 0)) == datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    assert tokens._as_utc(datetime(2026, 12, 10, 12, 0)) == datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    assert au._as_utc(datetime(2026, 12, 10, 12, 0)) == datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def test_ai_price_map_rejects_non_dict_document_and_non_dict_entry(monkeypatch) -> None:
    monkeypatch.setattr(au.settings, "ai_model_prices_json", '["not-a-dict"]')
    assert au.model_price_map() == {}
    monkeypatch.setattr(
        au.settings, "ai_model_prices_json", '{"bad-model": "not-a-dict", "good-model": {"input": 2, "output": 3}}'
    )
    prices = au.model_price_map()
    assert "bad-model" not in prices
    assert prices["good-model"] == {"input": 2.0, "output": 3.0}


def test_tracing_carrier_trace_id_and_attribute_helpers() -> None:
    carrier = tracing.carrier_from_headers({"Traceparent": "00-abc", "Tracestate": "vendor=1"})
    assert carrier == {"traceparent": "00-abc", "tracestate": "vendor=1"}

    class BrokenSpan:
        def get_span_context(self):
            raise RuntimeError("broken span")

    assert tracing.trace_id_of(BrokenSpan()) is None
    invalid = SimpleNamespace(get_span_context=lambda: SimpleNamespace(is_valid=False))
    assert tracing.trace_id_of(invalid) is None
    valid = SimpleNamespace(get_span_context=lambda: SimpleNamespace(is_valid=True, trace_id=0xABC))
    assert tracing.trace_id_of(valid) == format(0xABC, "032x")

    recorded: dict[str, object] = {}

    class FakeSpan:
        def set_attribute(self, key, value):
            recorded[key] = value

        def set_status(self, status):
            recorded["status"] = status

    span = FakeSpan()
    tracing.set_attributes(None, {"ignored": 1})
    tracing.set_attributes(span, {"skip": None, "kept": "value"})
    tracing.mark_error(None)
    tracing.mark_error(span, "boom")
    assert recorded["kept"] == "value" and "skip" not in recorded and "status" in recorded


def test_backup_sqlite_path_rejects_non_sqlite_dialect() -> None:
    fake_engine = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    with pytest.raises(ValueError, match="仅支持 SQLite"):
        backup.sqlite_path(fake_engine)


def test_diet_stats_build_progress_accepts_training_day_type(db) -> None:
    user = _fitness_user(db, username="进度训练日", goal="gain_muscle", fitness_goals=["gain_muscle"], profile_direction="fitness")
    out = ds.build_progress(db, user, date(2026, 12, 10), day_type="training")
    assert isinstance(out, dict) and out.get("date") == date(2026, 12, 10)
    no_type = ds.build_progress(db, user, date(2026, 12, 10))
    assert isinstance(no_type, dict)


# ---------------------------------------------------------------------------
# web：固定 IP 嵌套恢复、DNS 异常答案、URL 形态拒绝、Bing 结果清洗、图片 alt 提取
# ---------------------------------------------------------------------------


def test_pinned_ip_restores_previous_pin_when_nested() -> None:
    host = "pins.example.test"
    with web._pinned_ip(host, "1.1.1.1"):
        assert web._current_pin(host) == "1.1.1.1"
        with web._pinned_ip(host, "2.2.2.2"):
            assert web._current_pin(host) == "2.2.2.2"
        assert web._current_pin(host) == "1.1.1.1"
    assert web._current_pin(host) is None


def test_resolve_public_ip_handles_dns_errors_and_unusable_answers(monkeypatch) -> None:
    def fail(*_args, **_kwargs):
        raise socket.gaierror("no such host")

    monkeypatch.setattr(web.socket, "getaddrinfo", fail)
    with pytest.raises(web.WebError, match="域名解析失败"):
        web._resolve_public_ip("missing.example.test", 443)

    bad_answers = [
        (None, None, None, None, (123, 443)),
        (None, None, None, None, ("not-an-ip", 443)),
    ]
    monkeypatch.setattr(web.socket, "getaddrinfo", lambda *_a, **_k: bad_answers)
    with pytest.raises(web.WebError, match="域名解析失败"):
        web._resolve_public_ip("bad-answers.example.test", 443)
    monkeypatch.setattr(web.socket, "getaddrinfo", lambda *_a, **_k: [(None, None, None, None, ("8.8.8.8", 443))])
    assert web._resolve_public_ip("good.example.test", 443) == "8.8.8.8"
    monkeypatch.setattr(web.socket, "getaddrinfo", lambda *_a, **_k: [(None, None, None, None, ("127.0.0.1", 443))])
    with pytest.raises(web.WebError, match="内网或本机"):
        web._resolve_public_ip("private.example.test", 443)


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("", "不能为空"),
        ("https://example.test/" + "a" * 2100, "太长"),
        ("https://user:pass@example.test/", "账号密码"),
        ("https:///only-path", "缺少主机名"),
    ],
)
def test_validate_url_with_pin_rejects_malformed_urls_before_dns(url, message) -> None:
    with pytest.raises(web.WebError, match=message):
        web._validate_url_with_pin(url)


def test_parse_bing_html_relative_link_and_noise_blocks() -> None:
    html = (
        '<li class="b_algo"><div>没有标题链接</div></li>'
        '<li class="b_algo"><h2><a href="/search?q=egg">相对链接</a></h2><p>家常做法</p></li>'
        '<li class="b_algo"><h2><a href="https://example.test/empty">   </a></h2></li>'
        '<li class="b_algo"><h2><a href="javascript:alert(1)">坏协议</a></h2></li>'
        '<li class="b_algo"><h2><a href="https://ok.test/a"><span>番茄炒蛋</span></a></h2><p>家常做法</p></li>'
        '<li class="b_algo"><h2><a href="https://ok.test/a">重复番茄炒蛋</a></h2></li>'
    )
    results = web._parse_bing_html(html, 10)
    assert [item["title"] for item in results] == ["相对链接", "番茄炒蛋"]
    assert results[0]["url"].endswith("/search?q=egg") and results[0]["url"].startswith("http")
    assert results[1]["url"] == "https://ok.test/a" and results[1]["snippet"] == "家常做法"


def test_html_to_text_extracts_image_alt_but_ignores_empty_alt() -> None:
    title, text = web._html_to_text(
        "<html><head><title>页面标题</title></head><body><p>正文</p><img alt='图片说明'><img></body></html>"
    )
    assert title == "页面标题" and "正文" in text and "图片说明" in text


def test_html_to_text_parser_exception_falls_back_to_tag_stripping(monkeypatch) -> None:
    class BrokenExtractor:
        def feed(self, _raw_html):
            raise RuntimeError("parser exploded")

        def close(self):
            pass

    monkeypatch.setattr(web, "_TextExtractor", BrokenExtractor)
    title, text = web._html_to_text("<style>.x{}</style><p>正文还在</p><script>alert(1)</script>")
    assert title == "" and "正文还在" in text and "alert" not in text


def test_search_web_rejects_overlong_query_and_closes_own_client(monkeypatch) -> None:
    with pytest.raises(web.WebError, match="搜索词太长"):
        web.search_web("长" * 201)

    class Resp:
        text = '<li class="b_algo"><h2><a href="https://ok.test/a">番茄炒蛋</a></h2><p>做法</p></li>'

        def raise_for_status(self):
            return None

    created = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            self.closed = False
            created.append(self)

        def get(self, *args, **kwargs):
            return Resp()

        def close(self):
            self.closed = True

    monkeypatch.setattr(web, "get_shared_web_client", lambda: None)
    monkeypatch.setattr(web.httpx, "Client", FakeClient)
    out = web.search_web("番茄", max_results=1)
    assert out["count"] == 1 and len(created) == 1 and created[0].closed is True
