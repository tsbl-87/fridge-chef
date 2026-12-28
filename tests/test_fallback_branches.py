"""Agent 无大模型兜底路径的表驱动测试（追踪/进度/体重/_sdd_fallback 各意图分支）。"""

from __future__ import annotations

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import User
from app.services.agent import _sdd_fallback, _tracking_fallback
from app.services.food_nutrition import seed_food_nutrition
from data.seed import seed_recipes


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)
        seed_food_nutrition(session)
        yield session
    engine.dispose()


def _user(session: Session, name: str, **overrides) -> User:
    fields = {
        "sex": "male", "age": 30, "height_cm": 175, "weight_kg": 70,
        "activity_level": "moderate", "goal": "maintain",
    }
    fields.update(overrides)
    user = User(username=name, password_hash="x", **fields)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def test_tracking_fallback_progress_and_weight_branches(db) -> None:
    user = _user(db, "track_weight", target_weight_kg=65)
    for message in ("今天还能吃多少", "昨天还能吃多少"):
        out = _tracking_fallback(message, current_user=user, session=db)
        assert out is not None and out["engine"] == "rule"
    # 首次记录（change 为 None）、上升、下降、持平、目标距离和“斤”换算。
    for message in (
        "帮我记一下体重 70 公斤", "记一下体重 71 公斤", "记一下体重 69 公斤",
        "记一下体重 69kg", "记一下体重 138 斤",
    ):
        out = _tracking_fallback(message, current_user=user, session=db)
        assert out is not None and "体重" in out["text"]
    assert _tracking_fallback("今天天气不错", current_user=user, session=db) is None


def test_tracking_fallback_meal_record_and_missing_meal_type(db) -> None:
    user = _user(db, "track_meal")
    logged = _tracking_fallback("记一下午餐的番茄炒蛋", current_user=user, session=db)
    assert logged is not None and "番茄炒蛋" in logged["text"]
    ask = _tracking_fallback("记一下番茄炒蛋", current_user=user, session=db)
    assert ask is not None and "早餐" in ask["text"] and "餐次" in ask["text"]
    assert _tracking_fallback("记一下完全不存在的神秘菜", current_user=user, session=db) is None


def test_sdd_fallback_empty_month_reports_nutrition_and_risk(db) -> None:
    user = _user(db, "sdd_basic", profile_direction="medical")
    assert _sdd_fallback("", current_user=user, session=db) is None
    for message in (
        "上个月平均每天吃多少蛋白质", "上个月平均每天吃多少热量", "上个月平均怎么样",
        "最近7天周报", "这周怎么样",
    ):
        out = _sdd_fallback(message, current_user=user, session=db)
        assert out is not None, message
    found = _sdd_fallback("100克 鸡蛋多少", current_user=user, session=db)
    assert found is not None and "鸡蛋" in found["text"]
    missing = _sdd_fallback("100克 不存在的神秘食物多少", current_user=user, session=db)
    assert missing is not None and "没有找到" in missing["text"]
    # 无慢病标签时的风险复盘 / 健康规则提示分支。
    risk_empty = _sdd_fallback("周度风险复盘", current_user=user, session=db)
    assert risk_empty is not None and "还没有设置慢病标签" in risk_empty["text"]
    rules_empty = _sdd_fallback("糖尿病不能吃什么", current_user=user, session=db)
    assert rules_empty is not None and "还没有设置慢病标签" in rules_empty["text"]


def test_sdd_fallback_chronic_tags_exercises_and_day_targets(db) -> None:
    user = _user(db, "sdd_chronic", profile_direction="medical")
    tags = _sdd_fallback("我有糖尿病、高血压、痛风、高血脂", current_user=user, session=db)
    assert tags is not None and "已设置慢病标签" in tags["text"]
    db.refresh(user)
    risk = _sdd_fallback("周度风险复盘", current_user=user, session=db)
    assert risk is not None and "最近 7 天慢病风险复盘" in risk["text"]
    rules = _sdd_fallback("糖尿病不能吃什么", current_user=user, session=db)
    assert rules is not None and "红黑榜" in rules["text"]
    for message in ("帮我记一下慢跑30分钟", "打卡慢跑消耗200千卡"):
        out = _sdd_fallback(message, current_user=user, session=db)
        assert out is not None and "慢跑" in out["text"], message
    for message in ("训练日吃多少", "休息日热量多少"):
        out = _sdd_fallback(message, current_user=user, session=db)
        assert out is not None and ("参考" in out["text"]), message
    assert _sdd_fallback("跑步让我很开心", current_user=user, session=db) is None
