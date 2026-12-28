"""T-36/T-37 验收：健身档案接口 + Mifflin-St Jeor / TDEE / 模式调整 / 安全下限。"""

import json
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session, init_db
from app.main import app
from app.models import User
from app.services.fitness import (
    ACTIVITY_FACTORS,
    GOAL_ADJUST,
    apply_goal_choice,
    apply_profile_direction,
    calculate_bmr,
    calculate_targets,
    normalize_goal_choice,
    profile_direction,
    targets_for_user,
)
from app.services.tools import execute_tool

PROFILE = {
    "sex": "male",
    "age": 25,
    "height_cm": 175,
    "weight_kg": 70,
    "activity_level": "moderate",
    "goal": "gain_muscle",
    "target_weight_kg": 75,
}


@pytest.fixture()
def client_ctx():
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
    with TestClient(app) as test_client:
        yield test_client, engine
    app.dependency_overrides.clear()


def test_bmr_formula() -> None:
    assert calculate_bmr("male", 25, 175, 70) == 1673.75
    assert calculate_bmr("female", 30, 165, 60) == 1320.25
    assert ACTIVITY_FACTORS["sedentary"] == 1.2
    assert ACTIVITY_FACTORS["very_active"] == 1.9


def test_design_example_targets() -> None:
    result = calculate_targets("male", 25, 175, 70, "moderate", "gain_muscle")
    assert result["bmr"] == 1673.75
    assert result["tdee"] == pytest.approx(2594.31, abs=0.01)
    assert result["mode"] == "gain_muscle"
    assert result["mode_label"] == "增肌"
    assert result["mode_adjust_kcal"] == 250
    assert result["calorie_target_kcal"] == 2844
    assert result["protein_target_g"] == 126
    assert result["adjusted_to_safety_floor"] is False
    assert any("仅供参考" in note for note in result["notes"])


def test_all_goals_adjust_and_protein() -> None:
    for goal, adjust in GOAL_ADJUST.items():
        result = calculate_targets("male", 25, 175, 70, "moderate", goal)
        assert result["mode"] == goal
        assert result["mode_adjust_kcal"] == adjust
        assert abs(result["calorie_target_kcal"] - (result["tdee"] + adjust)) <= 1
        expected_protein = round(70 * (1.2 if goal == "maintain" else 1.8))
        assert result["protein_target_g"] == expected_protein
    assert calculate_targets("male", 25, 175, 70, "moderate", None)["mode"] == "maintain"


def test_safety_floor_and_underage_note() -> None:
    result = calculate_targets("female", 20, 150, 45, "sedentary", "lose_weight")
    assert result["calorie_target_kcal"] == 1200
    assert result["adjusted_to_safety_floor"] is True
    assert any("已按安全下限调整" in note for note in result["notes"])
    young = calculate_targets("female", 16, 160, 50, "light", "maintain")
    assert any("未成年人" in note for note in young["notes"])


def test_invalid_formula_inputs_raise() -> None:
    with pytest.raises(ValueError):
        calculate_targets("male", 25, 175, 70, "moderate", "eat_more")
    with pytest.raises(ValueError):
        calculate_targets("other", 25, 175, 70, "moderate", "maintain")
    with pytest.raises(ValueError):
        calculate_targets("male", 25, 175, 70, "weekend", "maintain")


def test_profile_api_empty_save_get_targets_and_switch(client_ctx) -> None:
    client, engine = client_ctx
    assert client.get("/api/profile").status_code == 401
    assert client.put("/api/profile", json=PROFILE).status_code == 401

    registered = client.post(
        "/api/auth/register", json={"username": "增肌小王", "password": "secret123"}
    )
    assert registered.status_code == 201
    user_id = registered.json()["user"]["id"]
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}

    denied = client.get("/api/profile", headers=headers)
    assert denied.status_code == 403
    assert "健身对话" in denied.json()["detail"]
    assert client.put("/api/profile", json=PROFILE, headers=headers).status_code == 403
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200

    empty = client.get("/api/profile", headers=headers)
    assert empty.status_code == 200
    empty_body = empty.json()
    assert empty_body == {"profile": None, "targets": None}
    assert "initial" not in empty_body
    assert client.get("/api/profile/targets", headers=headers).json() is None

    saved = client.put("/api/profile", json=PROFILE, headers=headers)
    assert saved.status_code == 200
    body = saved.json()
    assert "initial" not in body
    assert body["profile"]["sex"] == "male"
    assert body["profile"]["weight_kg"] == 70
    assert body["profile"]["goal"] == "gain_muscle"
    assert body["profile"]["direction"] == "fitness"
    assert body["profile"]["fitness_goals"] == ["gain_muscle"]
    assert body["profile"]["daily_calorie_target"] == 2844
    assert body["profile"]["protein_target_g"] == 126
    assert body["targets"]["bmr"] == 1673.75
    assert body["targets"]["tdee"] == pytest.approx(2594.31, abs=0.01)
    assert body["targets"]["calorie_target_kcal"] == 2844
    assert body["targets"]["protein_target_g"] == 126
    assert body["targets"]["mode"] == "gain_muscle"
    assert body["targets"]["mode_label"] == "增肌"
    assert body["targets"]["mode_adjust_kcal"] == 250

    again = client.get("/api/profile", headers=headers)
    assert again.json() == body
    assert client.get("/api/profile/targets", headers=headers).json() == body["targets"]

    with Session(engine) as session:
        user = session.get(User, user_id)
        assert user is not None
        assert user.daily_calorie_target == 2844
        assert user.protein_target_g == 126
        assert user.target_weight_kg == 75

    switched = client.put(
        "/api/profile",
        json={**PROFILE, "goal": "lose_fat", "taste_prefs": [" 清淡 ", "清淡", ""], "allergens": ["Peanut"]},
        headers=headers,
    )
    assert switched.status_code == 200
    new_body = switched.json()
    assert new_body["targets"]["mode"] == "lose_fat"
    assert new_body["targets"]["mode_adjust_kcal"] == -400
    assert new_body["targets"]["calorie_target_kcal"] == 2194
    assert new_body["profile"]["taste_prefs"] == ["清淡"]
    assert new_body["profile"]["allergens"] == ["peanut"]
    assert new_body["profile"]["fitness_goals"] == ["lose_fat"]


def test_profile_api_safety_floor_and_validation(client_ctx) -> None:
    client, _engine = client_ctx
    registered = client.post(
        "/api/auth/register", json={"username": "小体重", "password": "secret123"}
    )
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    payload = {
        "sex": "female",
        "age": 20,
        "height_cm": 150,
        "weight_kg": 45,
        "activity_level": "sedentary",
        "goal": "lose_weight",
    }
    response = client.put("/api/profile", json=payload, headers=headers)
    assert response.status_code == 200
    targets = response.json()["targets"]
    assert targets["calorie_target_kcal"] == 1200
    assert targets["adjusted_to_safety_floor"] is True
    assert any("已按安全下限调整" in note for note in targets["notes"])

    assert client.put("/api/profile", json={**payload, "age": 9}, headers=headers).status_code == 422
    assert client.put("/api/profile", json={**payload, "sex": "x"}, headers=headers).status_code == 422
    assert client.put("/api/profile", json={**payload, "goal": "bulk"}, headers=headers).status_code == 422


def test_profile_two_directions_multi_goals(client_ctx) -> None:
    client, _engine = client_ctx
    registered = client.post(
        "/api/auth/register", json={"username": "方向多选", "password": "secret123"}
    )
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    multi = {**PROFILE, "goal": "gain_muscle", "fitness_goals": ["gain_muscle", "body_recomp"]}
    response = client.put("/api/profile", json=multi, headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["profile"]["direction"] == "fitness"
    assert body["profile"]["fitness_goals"] == ["gain_muscle", "body_recomp"]
    assert body["profile"]["goal"] == "gain_muscle"
    assert body["targets"]["mode"] == "gain_muscle"
    assert body["targets"]["calorie_target_kcal"] == 2844

    switched = client.put(
        "/api/profile",
        json={**multi, "goal": "body_recomp"},
        headers=headers,
    )
    assert switched.status_code == 200
    assert switched.json()["profile"]["fitness_goals"] == ["gain_muscle", "body_recomp"]
    assert switched.json()["targets"]["mode"] == "body_recomp"
    assert switched.json()["targets"]["mode_adjust_kcal"] == 0
    assert switched.json()["targets"]["calorie_target_kcal"] == 2594

    healthy = client.put(
        "/api/profile",
        json={**multi, "goal": "maintain", "fitness_goals": []},
        headers=headers,
    )
    assert healthy.status_code == 200
    healthy_body = healthy.json()
    assert healthy_body["profile"]["direction"] == "healthy"
    assert healthy_body["profile"]["fitness_goals"] == []
    assert healthy_body["profile"]["goal"] == "maintain"
    assert healthy_body["targets"]["mode"] == "maintain"
    assert healthy_body["targets"]["calorie_target_kcal"] == 2594
    assert healthy_body["targets"]["protein_target_g"] == 84

    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    bad_primary = client.put(
        "/api/profile",
        json={**multi, "goal": "lose_fat"},
        headers=headers,
    )
    assert bad_primary.status_code == 422
    assert "主目标" in bad_primary.json()["detail"]
    assert client.put(
        "/api/profile",
        json={**multi, "goal": "maintain", "fitness_goals": ["maintain"]},
        headers=headers,
    ).status_code == 422


def test_goal_tools_save_and_read() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(
            username="工具多选",
            password_hash="x",
            sex="male",
            age=25,
            height_cm=175,
            weight_kg=70,
            activity_level="moderate",
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        result = execute_tool(
            "set_fitness_goals",
            {"fitness_goals": ["gain_muscle", "body_recomp"], "primary_goal": "gain_muscle"},
            current_user=user,
            session=session,
        )
        assert "error" not in result
        assert result["profile"]["direction"] == "fitness"
        assert result["profile"]["fitness_goals"] == ["gain_muscle", "body_recomp"]
        assert result["targets"]["calorie_target_kcal"] == 2844
        fetched = execute_tool("get_fitness_profile", {}, current_user=user, session=session)
        assert fetched["profile"]["goal"] == "gain_muscle"
        assert fetched["profile"]["fitness_goals"] == ["gain_muscle", "body_recomp"]
        healthy = execute_tool(
            "set_fitness_goals",
            {"fitness_goals": [], "primary_goal": "maintain"},
            current_user=user,
            session=session,
        )
        assert healthy["profile"]["direction"] == "healthy"
        assert healthy["targets"]["mode"] == "maintain"
        medical = execute_tool(
            "set_health_mode", {"mode": "medical"}, current_user=user, session=session
        )
        assert "error" not in medical
        assert medical["profile"]["direction"] == "medical"
        assert medical["profile"]["fitness_goals"] == []
        assert medical["profile"]["goal"] == "maintain"
        assert medical["targets"]["mode"] == "maintain"
        assert "不能替代医生" in medical["message"]
        assert "error" in execute_tool(
            "set_health_mode", {"mode": "fitness"}, current_user=user, session=session
        )
        bad = execute_tool(
            "set_fitness_goals",
            {"fitness_goals": ["lose_fat"], "primary_goal": "gain_muscle"},
            current_user=user,
            session=session,
        )
        assert "主目标" in bad["error"]


def test_sqlite_migration_backfills_fitness_goals(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            'CREATE TABLE "user" (id INTEGER PRIMARY KEY, username VARCHAR NOT NULL, '
            "password_hash VARCHAR NOT NULL, goal VARCHAR)"
        )
        conn.exec_driver_sql(
            'INSERT INTO "user" (id, username, password_hash, goal) '
            "VALUES (1, 'old', 'x', 'gain_muscle')"
        )
    init_db(engine)
    with engine.connect() as conn:
        columns = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(user)")]
        assert "fitness_goals" in columns
        assert "profile_direction" in columns
        raw = conn.exec_driver_sql(
            "SELECT fitness_goals FROM user WHERE id = 1"
        ).scalar_one()
        assert json.loads(raw) == ["gain_muscle"]
        assert conn.exec_driver_sql(
            "SELECT profile_direction FROM user WHERE id = 1"
        ).scalar_one() == "fitness"


def test_profile_body_update_keeps_goal_choice(client_ctx) -> None:
    """档案页只改身体数据时，不应把聊天里选的方向和目标清掉。"""
    client, _engine = client_ctx
    registered = client.post(
        "/api/auth/register", json={"username": "只改身体", "password": "secret123"}
    )
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    selected = {
        **PROFILE, "goal": "gain_muscle",
        "fitness_goals": ["gain_muscle", "body_recomp"],
    }
    assert client.put("/api/profile", json=selected, headers=headers).status_code == 200
    body_only = {
        "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 71,
        "activity_level": "moderate", "target_weight_kg": 75,
    }
    updated = client.put("/api/profile", json=body_only, headers=headers)
    assert updated.status_code == 200
    updated_body = updated.json()
    assert updated_body["profile"]["fitness_goals"] == ["gain_muscle", "body_recomp"]
    assert updated_body["profile"]["goal"] == "gain_muscle"
    assert updated_body["profile"]["direction"] == "fitness"
    assert updated_body["targets"]["mode"] == "gain_muscle"
    assert updated_body["targets"]["calorie_target_kcal"] == 2860


def test_medical_direction_hides_fitness_profile_until_switching_back(client_ctx) -> None:
    client, engine = client_ctx
    registered = client.post(
        "/api/auth/register", json={"username": "医疗模式", "password": "secret123"}
    )
    assert registered.status_code == 201
    user_id = registered.json()["user"]["id"]
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    healthy = {**PROFILE, "goal": "maintain", "fitness_goals": []}
    assert client.put("/api/profile", json=healthy, headers=headers).status_code == 200
    with Session(engine) as session:
        user = session.get(User, user_id)
        assert user is not None
        targets = apply_profile_direction(user, "medical")
        assert targets is not None and targets["mode"] == "maintain"
        session.add(user)
        session.commit()

    assert client.get("/api/profile", headers=headers).status_code == 403
    assert client.put("/api/profile", json=healthy, headers=headers).status_code == 403
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    recovered = client.get("/api/profile", headers=headers)
    assert recovered.status_code == 200
    assert recovered.json()["profile"]["weight_kg"] == 70


def test_profile_api_saves_dietary_restrictions_and_medical_notes(client_ctx) -> None:
    client, _engine = client_ctx
    registered = client.post(
        "/api/auth/register", json={"username": "饮食限制", "password": "secret123"}
    )
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    payload = {
        **PROFILE,
        "allergens": ["Peanut"],
        "dietary_restrictions": [" 不吃牛肉 ", "低糖", "低糖"],
        "medical_notes": " 医嘱：避免含酒精饮料 ",
    }
    saved = client.put("/api/profile", json=payload, headers=headers)
    assert saved.status_code == 200
    profile = saved.json()["profile"]
    assert profile["allergens"] == ["peanut"]
    assert profile["dietary_restrictions"] == ["不吃牛肉", "低糖"]
    assert profile["medical_notes"] is None

    body_only = {
        "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
        "activity_level": "moderate",
    }
    kept = client.put("/api/profile", json=body_only, headers=headers).json()["profile"]
    assert kept["dietary_restrictions"] == ["不吃牛肉", "低糖"]
    assert kept["medical_notes"] is None

    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "medical"}
    ).status_code == 200
    rules = client.get("/api/medical/rules", headers=headers)
    assert rules.status_code == 200
    assert rules.json()["medical_notes"] == "医嘱：避免含酒精饮料"
    cleared = client.post(
        "/api/medical/chronic-tags",
        headers=headers,
        json={"tags": [], "medical_notes": ""},
    )
    assert cleared.status_code == 200
    assert client.get("/api/medical/rules", headers=headers).json()["medical_notes"] == ""


def test_targets_for_user_returns_none_when_profile_missing_or_invalid() -> None:
    assert targets_for_user(User(username="资料空", password_hash="x")) is None
    invalid_sex = User(
        username="性别无效",
        password_hash="x",
        sex="other",
        age=25,
        height_cm=175,
        weight_kg=70,
        activity_level="moderate",
    )
    assert targets_for_user(invalid_sex) is None


def test_normalize_goal_choice_dedupes_and_validates() -> None:
    assert normalize_goal_choice(["gain_muscle", "gain_muscle", "lose_fat"]) == (
        ["gain_muscle", "lose_fat"],
        "gain_muscle",
    )
    assert normalize_goal_choice(None) == ([], "maintain")
    assert normalize_goal_choice(None, "maintain") == ([], "maintain")
    assert normalize_goal_choice(["body_recomp"], None) == (["body_recomp"], "body_recomp")
    with pytest.raises(ValueError, match="只能从"):
        normalize_goal_choice(["eat_more"])
    with pytest.raises(ValueError, match="健康饮食"):
        normalize_goal_choice(None, "gain_muscle")
    with pytest.raises(ValueError, match="主目标"):
        normalize_goal_choice(["gain_muscle"], "lose_fat")


def test_apply_profile_direction_rejects_invalid_combinations() -> None:
    user = User(
        username="方向校验",
        password_hash="x",
        sex="male",
        age=25,
        height_cm=175,
        weight_kg=70,
        activity_level="moderate",
    )
    with pytest.raises(ValueError, match="方向只能选"):
        apply_profile_direction(user, "cheat_day")
    with pytest.raises(ValueError, match="不设健身目标"):
        apply_profile_direction(user, "medical", fitness_goals=["gain_muscle"])
    with pytest.raises(ValueError, match="只能是 maintain"):
        apply_profile_direction(user, "medical", primary_goal="gain_muscle")
    # 允许用户先直接切到健身模式，不弹窗强迫选目标；目标可在后续对话里再补。
    assert apply_profile_direction(user, "fitness") is not None
    assert user.fitness_goals == [] and user.goal == "maintain"
    assert profile_direction(user) == "fitness"
    assert apply_profile_direction(user, "healthy") is not None
    assert profile_direction(user) == "healthy"


def test_apply_goal_choice_updates_direction_and_goal_but_not_unknown_fields() -> None:
    user = User(
        username="切换方向",
        password_hash="x",
        sex="female",
        age=30,
        height_cm=165,
        weight_kg=60,
        activity_level="light",
    )
    targets = apply_goal_choice(user, ["lose_fat", "body_recomp"], primary_goal="body_recomp")
    assert targets is not None and targets["mode"] == "body_recomp"
    assert user.fitness_goals == ["lose_fat", "body_recomp"]
    assert user.goal == "body_recomp"
    assert user.profile_direction == "fitness"
    assert user.daily_calorie_target == targets["calorie_target_kcal"]

    # 没有身体档案时仍可记录选择，但不伪造热量目标。
    thin = User(username="缺档案", password_hash="x")
    assert apply_goal_choice(thin, ["gain_muscle"]) is None
    assert thin.goal == "gain_muscle" and thin.daily_calorie_target is None
    assert profile_direction(thin) == "fitness"

    healthy = User(username="回普通", password_hash="x")
    assert apply_profile_direction(healthy, "healthy") is None
    assert healthy.fitness_goals == [] and healthy.goal == "maintain"
    assert profile_direction(healthy) == "healthy"

def test_direction_endpoint_switches_without_chat_and_works_with_empty_profile(client_ctx) -> None:
    client, _engine = client_ctx
    registered = client.post("/api/auth/register", json={"username": "方向小王", "password": "secret123"})
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
    state = client.get("/api/profile/direction", headers=headers)
    assert state.status_code == 200
    assert state.json()["direction"] == "healthy"

    fitness = client.post(
        "/api/profile/direction", headers=headers,
        json={"direction": "fitness", "fitness_goals": ["lose_fat"], "primary_goal": "lose_fat"},
    )
    assert fitness.status_code == 200
    assert fitness.json()["direction"] == "fitness"
    assert fitness.json()["fitness_goals"] == ["lose_fat"]
    assert client.get("/api/profile/direction", headers=headers).json()["direction"] == "fitness"
    assert client.get("/api/chat/history", headers=headers).json() == []

    assert client.post("/api/profile/direction", headers=headers, json={"direction": "healthy"}).status_code == 200
    empty_fitness = client.post("/api/profile/direction", headers=headers, json={"direction": "fitness"})
    assert empty_fitness.status_code == 200
    assert empty_fitness.json()["direction"] == "fitness"
    assert empty_fitness.json()["fitness_goals"] == []
    medical = client.post("/api/profile/direction", headers=headers, json={"direction": "medical"})
    assert medical.status_code == 200 and medical.json()["direction"] == "medical"


def test_new_user_has_no_reference_profile_until_real_data_is_saved(client_ctx) -> None:
    client, _engine = client_ctx
    registered = client.post(
        "/api/auth/register", json={"username": "参考画像用户", "password": "secret123"}
    )
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
    progress = client.get("/api/fitness/progress", headers=headers)
    assert progress.status_code == 200
    body = progress.json()
    assert "reference_profile" not in body
    assert "reference_profile_note" not in body
    assert body["calories"]["target"] is None
    assert body["protein_g"]["target"] is None

    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    saved = client.put("/api/profile", json=PROFILE, headers=headers)
    assert saved.status_code == 200
    after = client.get("/api/fitness/progress", headers=headers).json()
    assert "reference_profile" not in after
    assert "reference_profile_note" not in after
    assert after["calories"]["target"] > 0
    assert client.get("/api/chat/history", headers=headers).json() == []
