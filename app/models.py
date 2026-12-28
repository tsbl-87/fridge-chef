"""SQLModel 数据模型：核心业务表 + 安全撤销表（T-08 起）。"""

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import JSON, Column, Index, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    """SQLModel 0.0.51 的 UTCDateTime 要求带时区；统一存 UTC。"""
    return datetime.now(UTC)


class User(SQLModel, table=True):
    __tablename__ = "user"
    # SQLite 默认会复用被删除的最大 rowid；认证主体 id 绝不能复用，否则旧 JWT 会落到新账号。
    __table_args__ = {"sqlite_autoincrement": True}

    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True, min_length=1, max_length=20)
    password_hash: str
    created_at: datetime = Field(default_factory=utcnow)

    # 健身档案（可空：未填=传统用户）
    sex: str | None = None  # male / female
    age: int | None = None
    height_cm: float | None = None
    weight_kg: float | None = None
    activity_level: str | None = None  # sedentary/light/moderate/active/very_active
    goal: str | None = None  # gain_weight/gain_muscle/lose_weight/lose_fat/body_recomp/maintain
    fitness_goals: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    profile_direction: str = "healthy"  # fitness / healthy / medical
    target_weight_kg: float | None = None
    daily_calorie_target: int | None = None
    protein_target_g: int | None = None
    fitness_scene: str | None = None  # home / gym，记住用户选择的运动场景

    # v1.7 口味 / v2.0 过敏原、自适应 TDEE
    taste_prefs: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    allergens: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    dietary_restrictions: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    medical_notes: str | None = None
    # 慢病标签（type2_diabetes / hypertension / gout / hyperlipidemia）与每周训练频次。
    chronic_tags: list[str] | None = Field(default_factory=list, sa_column=Column(JSON, nullable=True))
    training_days_per_week: int | None = None
    favorite_groups: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    adaptive_tdee_kcal: float | None = None
    tdee_confidence: str | None = None
    tdee_updated_at: datetime | None = None
    # access token 版本：登出全部设备时 +1，旧 access token 的 ver 不匹配即失效
    token_version: int = 0
    # 敏感个人信息（健康档案/过敏/慢病等）单独同意的版本与时间；空 = 未同意。
    sensitive_consent_version: str | None = None
    sensitive_consent_at: datetime | None = None
    # 长期记忆总开关：开启时自动注入并在对话里自动记录稳定偏好；关闭时不注入、不写。
    memory_enabled: bool = True
    # 优质蛋白优先：开启时在既有优先级之后给真正含优质主料的菜小幅加分与标识；可随时关闭。
    prefer_high_quality_protein: bool = True


class PantryItem(SQLModel, table=True):
    __tablename__ = "pantry_item"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    name: str = Field(index=True)
    quantity: float = 1
    unit: str = "份"
    category: str | None = None
    expires_at: date | None = None
    source: str = "manual"
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Recipe(SQLModel, table=True):
    __tablename__ = "recipe"

    id: int | None = Field(default=None, primary_key=True)
    title: str
    description: str = ""
    ingredients: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    steps: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    # 与 steps 按下标对应的可选步骤图 URL（/static/ 或 https）；空字符串 = 该步无图。
    step_images: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    time_minutes: int = 30
    difficulty: str = "easy"  # easy / medium
    tags: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    cuisine: str = ""
    meal_scenes: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    servings: int = 2

    # 每份营养（估算）
    calories_kcal: int = 0
    protein_g: float = 0.0
    carbs_g: float | None = None
    fat_g: float | None = None
    goal_tags: list[str] = Field(default_factory=list, sa_column=Column(JSON))

    # 好吃 / 过敏原
    flavor_tags: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    tasty_score: float = 0.0
    rating_avg: float | None = None
    rating_count: int = 0
    allergens: list[str] = Field(default_factory=list, sa_column=Column(JSON))

    # 我的菜谱：owner_id 为空 = 内置；非空 = 自定义
    owner_id: int | None = Field(default=None, foreign_key="user.id", index=True)
    is_custom: bool = False
    source: str = "builtin"  # builtin / ai
    created_at: datetime = Field(default_factory=utcnow)


class Favorite(SQLModel, table=True):
    __tablename__ = "favorite"
    __table_args__ = (UniqueConstraint("user_id", "recipe_id", name="uq_favorite_user_recipe"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    recipe_id: int = Field(foreign_key="recipe.id", index=True)
    note: str = ""
    group_name: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class ShoppingItem(SQLModel, table=True):
    __tablename__ = "shopping_item"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    name: str
    quantity: str | None = None
    unit: str | None = None
    done: bool = False
    created_at: datetime = Field(default_factory=utcnow)


class Reminder(SQLModel, table=True):
    __tablename__ = "reminder"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    ingredient_id: int | None = Field(default=None, foreign_key="pantry_item.id")
    text: str
    remind_at: datetime
    sent: bool = False


class CookHistory(SQLModel, table=True):
    __tablename__ = "cook_history"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    recipe_id: int = Field(foreign_key="recipe.id", index=True)
    cooked_at: datetime = Field(default_factory=utcnow)


class Conversation(SQLModel, table=True):
    """一条可回到的对话：名称来自首条用户提问，支持手动重命名。"""

    __tablename__ = "conversation"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    title: str = Field(default="新对话", max_length=40)
    title_is_auto: bool = Field(default=True)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ChatMessage(SQLModel, table=True):
    __tablename__ = "chat_message"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    conversation_id: int | None = Field(default=None, index=True)
    role: str  # user / assistant
    content: str
    # 结构化餐单卡片（周计划/单日计划），与助手消息一起持久化，历史回放可重现卡片。
    meal_plan: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    # 推荐菜按钮关联的菜谱 id/标题；与回答一起持久化，历史回放仍可点“看做法”。
    recommendations: list[dict[str, Any]] | None = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    created_at: datetime = Field(default_factory=utcnow)


class UserMemory(SQLModel, table=True):
    """用户长期记忆：显式、可编辑、跨会话注入的稳定事实 / 偏好。"""

    __tablename__ = "user_memory"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    kind: str = Field(default="fact", max_length=20)  # fact / preference / goal / routine
    content: str = Field(max_length=240)
    source: str = Field(default="user", max_length=20)  # user / assistant
    source_message_id: int | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class MealLog(SQLModel, table=True):
    __tablename__ = "meal_log"
    __table_args__ = (Index("ix_meal_log_user_eaten_at", "user_id", "eaten_at"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    recipe_id: int | None = Field(default=None, foreign_key="recipe.id")
    dish_name: str | None = None
    source: str = "recipe"  # recipe / photo / manual
    meal_type: str = "lunch"  # breakfast/lunch/dinner/snack
    servings: float = 1
    eaten_at: datetime = Field(default_factory=utcnow)
    calories_kcal: int = 0
    protein_g: float = 0.0
    # SDD V1.0 的完整饮食记录字段：三大营养素、钠/GI/嘌呤、重量、来源图片与风险提示。
    weight_g: float | None = None
    carbs_g: float = 0.0
    fat_g: float = 0.0
    fiber_g: float = 0.0
    added_sugar_g: float = 0.0
    sodium_mg: float | None = None
    gi_value: int | None = None
    purine_level: str | None = None
    purine_mg: float | None = None
    image_url: str | None = None
    food_groups: list[str] | None = Field(default_factory=list, sa_column=Column(JSON, nullable=True))
    risk_flags: list[dict[str, Any]] | None = Field(default_factory=list, sa_column=Column(JSON, nullable=True))


class WeightLog(SQLModel, table=True):
    __tablename__ = "weight_log"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    weight_kg: float
    recorded_at: datetime = Field(default_factory=utcnow)


class RecipeRating(SQLModel, table=True):
    __tablename__ = "recipe_rating"
    __table_args__ = (UniqueConstraint("user_id", "recipe_id", name="uq_rating_user_recipe"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    recipe_id: int = Field(foreign_key="recipe.id", index=True)
    rating: int = Field(ge=1, le=5)
    created_at: datetime = Field(default_factory=utcnow)


class RevokedToken(SQLModel, table=True):
    """已登出/吊销的访问令牌；比 JWT 到期时间短的记录可在清理时删除。"""

    __tablename__ = "revoked_token"

    jti: str = Field(primary_key=True, max_length=64)
    expires_at: datetime
    revoked_at: datetime = Field(default_factory=utcnow)


class RefreshToken(SQLModel, table=True):
    """不透明刷新令牌（只存 SHA-256 哈希）；同一 family_id 轮换，复用即撤销整族。"""

    __tablename__ = "refresh_token"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    family_id: str = Field(index=True, max_length=64)
    token_hash: str = Field(index=True, unique=True, max_length=64)
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime
    used_at: datetime | None = None
    revoked_at: datetime | None = None
    replaced_by_hash: str | None = Field(default=None, max_length=64)


class RateLimitBucket(SQLModel, table=True):
    """共享限流固定窗口计数：key = 作用域:身份:窗口号（SQLite 原子 UPSERT）。"""

    __tablename__ = "rate_limit_bucket"

    key: str = Field(primary_key=True, max_length=255)
    count: int = 0
    expires_at: float = Field(default=0.0, index=True)


class AIUsageRecord(SQLModel, table=True):
    """每次 LLM 调用后的 token 用量账本（按用户持久化，用于日/月预算）。"""

    __tablename__ = "ai_usage_record"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    operation: str = Field(default="chat", max_length=32, index=True)
    model: str = Field(default="unknown", max_length=128)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_prompt_tokens: int = 0
    total_tokens: int = 0
    created_at: datetime = Field(default_factory=utcnow, index=True)


class AIQuotaReservation(SQLModel, table=True):
    """进行中的 AI 请求预留的 token 额度；完成后立刻释放，崩溃时按 expires_at 过期。"""

    __tablename__ = "ai_quota_reservation"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    tokens: int = 0
    created_at: datetime = Field(default_factory=utcnow, index=True)
    expires_at: datetime = Field(default_factory=utcnow, index=True)


class AIQuotaLock(SQLModel, table=True):
    """按用户串行化「查预算 → 写预留」的事务，防止并发请求同时通过检查。"""

    __tablename__ = "ai_quota_lock"

    user_id: int = Field(primary_key=True)
    touched_at: datetime = Field(default_factory=utcnow)


class AuditEvent(SQLModel, table=True):
    """安全审计事件（登录/刷新/登出/改名/隐私权利等）。只存行为元数据，不存密码或 token。"""

    __tablename__ = "audit_event"

    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=utcnow, index=True)
    # 不设外键：删号后保留；删号会先把该用户的审计事件清掉，再留一条 user_id=None 的删除事件。
    user_id: int | None = Field(default=None, index=True)
    action: str = Field(max_length=64, index=True)
    outcome: str = Field(default="success", max_length=16)
    request_id: str | None = Field(default=None, max_length=64)
    client_ip: str | None = Field(default=None, max_length=64)
    detail: str | None = Field(default=None, max_length=500)


class FoodNutrition(SQLModel, table=True):
    """本地食物营养库（每 100g 估值）——支持营养查询工具与慢病规则校验。"""

    __tablename__ = "food_nutrition"

    id: int | None = Field(default=None, primary_key=True)
    food_name: str = Field(index=True, unique=True, max_length=80)
    aliases: list[str] | None = Field(default_factory=list, sa_column=Column(JSON, nullable=True))
    food_group: str = Field(default="other", max_length=30)
    calories_kcal: float = 0.0
    protein_g: float = 0.0
    carbs_g: float = 0.0
    fat_g: float = 0.0
    fiber_g: float = 0.0
    sodium_mg: float = 0.0
    added_sugar_g: float = 0.0
    gi_value: int | None = None
    purine_mg: float = 0.0
    purine_level: str = "low"
    serving_grams: float = 100.0
    source: str = Field(default="本地估算（课程演示近似值，非权威成分表）", max_length=200)


class ExerciseLog(SQLModel, table=True):
    """运动消耗记录：用于当日热量/蛋白质额度调整。"""

    __tablename__ = "exercise_log"
    __table_args__ = (Index("ix_exercise_log_user_logged_at", "user_id", "logged_at"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    exercise_name: str = Field(max_length=80)
    duration_minutes: float = 0.0
    intensity: str = "medium"
    calories_burned: float = 0.0
    note: str | None = Field(default=None, max_length=200)
    logged_at: datetime = Field(default_factory=utcnow, index=True)
    created_at: datetime = Field(default_factory=utcnow)


class WorkoutPreference(SQLModel, table=True):
    """健身习惯偏好：每周目标与站内训练提醒设置。"""

    __tablename__ = "workout_preference"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True, unique=True)
    reminder_enabled: bool = False
    reminder_time: str = Field(default="19:30", max_length=5)
    reminder_days: list[int] = Field(default_factory=lambda: [1, 3, 5], sa_column=Column(JSON))
    weekly_goal: int = 3
    archived_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class WorkoutCheckin(SQLModel, table=True):
    """每天一条轻打卡：训练或主动恢复日都算保持习惯。"""

    __tablename__ = "workout_checkin"
    __table_args__ = (
        UniqueConstraint("user_id", "checkin_date", name="uq_workout_checkin_user_date"),
        Index("ix_workout_checkin_user_date", "user_id", "checkin_date"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    checkin_date: date = Field(index=True)
    kind: str = Field(default="workout", max_length=16)  # workout / rest
    workout_id: str = Field(default="", max_length=64)
    workout_name: str = Field(default="", max_length=80)
    minutes: int = 0
    energy_before: str = Field(default="ok", max_length=16)
    soreness_before: str = Field(default="none", max_length=16)
    completed_items: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    note: str | None = Field(default=None, max_length=200)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class MedicalPreference(SQLModel, table=True):
    """医疗线偏好：仅用户主动开启、且在医疗方向未归档时发送每周风险提醒。"""

    __tablename__ = "medical_preference"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True, unique=True)
    reminder_enabled: bool = False
    reminder_time: str = Field(default="09:00", max_length=5)
    reminder_weekday: int = 1  # 周一=1 … 周日=7
    archived_at: datetime | None = None
    last_acknowledged_on: date | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class MedicalActionCheckin(SQLModel, table=True):
    """医疗每日小行动：一天一条，只记录用户勾选完成的通用饮食行动，不代替治疗。"""

    __tablename__ = "medical_action_checkin"
    __table_args__ = (
        UniqueConstraint("user_id", "checkin_date", name="uq_medical_action_checkin_user_date"),
        Index("ix_medical_action_checkin_user_date", "user_id", "checkin_date"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    checkin_date: date = Field(index=True)
    action_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


ALL_TABLES = [
    "user",
    "pantry_item",
    "recipe",
    "favorite",
    "shopping_item",
    "reminder",
    "cook_history",
    "chat_message",
    "meal_log",
    "weight_log",
    "recipe_rating",
    "revoked_token",
    "refresh_token",
    "rate_limit_bucket",
    "ai_usage_record",
    "audit_event",
    "workout_preference",
    "workout_checkin",
    "medical_preference",
    "medical_action_checkin",
]
