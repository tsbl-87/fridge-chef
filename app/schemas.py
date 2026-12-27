"""Pydantic 请求 / 响应模型（T-09 起）。"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

FitnessGoal = Literal[
    "gain_weight", "gain_muscle", "lose_weight", "lose_fat", "body_recomp", "maintain"
]


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str


class RegisterRequest(BaseModel):
    username: str = Field(min_length=1, max_length=20)
    password: str = Field(min_length=8, max_length=72)

    @field_validator("username")
    @classmethod
    def username_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("用户名不能为空")
        return value


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=20)
    password: str = Field(min_length=1, max_length=72)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    user: UserPublic


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=256)


class LogoutRequest(BaseModel):
    refresh_token: str | None = Field(default=None, min_length=20, max_length=256)


class UsernameUpdate(BaseModel):
    username: str = Field(min_length=1, max_length=20)

    @field_validator("username")
    @classmethod
    def username_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("用户名不能为空")
        return value


class PantryItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    quantity: float = Field(default=1, gt=0)
    unit: str = Field(default="份", min_length=1, max_length=20)
    category: str | None = Field(default=None, max_length=30)
    expires_at: date | None = None

    @field_validator("name", "unit")
    @classmethod
    def strip_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("不能为空")
        return value


class PantryItemUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    quantity: float | None = Field(default=None, gt=0)
    unit: str | None = Field(default=None, min_length=1, max_length=20)
    category: str | None = Field(default=None, max_length=30)
    expires_at: date | None = None

    @field_validator("name", "unit")
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("不能为空")
        return value


class PantryBulkCreate(BaseModel):
    items: list[PantryItemCreate] = Field(min_length=1, max_length=100)


class ShoppingItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    quantity: str | None = Field(default=None, max_length=30)
    unit: str | None = Field(default=None, max_length=20)

    @field_validator("name")
    @classmethod
    def strip_shopping_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("不能为空")
        return value


class ShoppingItemUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    quantity: str | None = Field(default=None, max_length=30)
    unit: str | None = Field(default=None, max_length=20)
    done: bool | None = None


class RecommendRequest(BaseModel):
    limit: int = Field(default=3, ge=1, le=20)
    max_time_minutes: int | None = Field(default=None, ge=1, le=300)
    goal: FitnessGoal | None = None
    extra_ingredients: list[str] = Field(default_factory=list, max_length=30)
    taste: list[str] = Field(default_factory=list, max_length=20)
    craving: bool = False


class ChatHistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: int | None = Field(default=None, ge=1)
    history: list[ChatHistoryItem] | None = Field(default=None, max_length=20)

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("message 不能为空")
        return value


class ConversationRename(BaseModel):
    title: str = Field(min_length=1, max_length=40)

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("对话名称不能为空")
        return value


class CookingQuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    step_index: int | None = Field(default=None, ge=1, le=100)


class HealthDietRequest(BaseModel):
    question: str | None = Field(default=None, max_length=500)
    focus: str | None = Field(default=None, max_length=30)
    limit: int = Field(default=5, ge=1, le=10)


class ImageRecognitionRequest(BaseModel):
    image_base64: str = Field(min_length=8, max_length=15_000_000)
    mime_type: str = Field(default="image/jpeg", max_length=40)
    limit: int = Field(default=5, ge=3, le=5)


Sex = Literal["male", "female"]
ActivityLevel = Literal["sedentary", "light", "moderate", "active", "very_active"]
FitnessSubGoal = Literal["gain_muscle", "gain_weight", "lose_fat", "lose_weight", "body_recomp"]
ProfileDirection = Literal["fitness", "healthy", "medical"]


class ProfileUpdate(BaseModel):
    sex: Sex
    age: int = Field(ge=10, le=100)
    height_cm: float = Field(ge=100, le=250)
    weight_kg: float = Field(ge=25, le=300)
    activity_level: ActivityLevel
    goal: FitnessGoal | None = None
    fitness_goals: list[FitnessSubGoal] | None = Field(default=None, max_length=5)
    target_weight_kg: float | None = Field(default=None, ge=25, le=300)
    taste_prefs: list[str] | None = Field(default=None, max_length=20)
    allergens: list[str] | None = Field(default=None, max_length=20)
    dietary_restrictions: list[str] | None = Field(default=None, max_length=20)
    medical_notes: str | None = Field(default=None, max_length=500)
    chronic_tags: list[str] | None = Field(default=None, max_length=4)
    training_days_per_week: int | None = Field(default=None, ge=1, le=7)


class NutritionTargets(BaseModel):
    bmr: float
    tdee: float
    formula_tdee: float | None = None
    tdee_source: str = "formula"
    confidence: str = "low"
    calorie_target_kcal: int
    protein_target_g: int
    mode: FitnessGoal
    mode_label: str
    mode_adjust_kcal: int
    adjusted_to_safety_floor: bool
    notes: list[str]
    carbs_target_g: int = 0
    fat_target_g: int = 0
    fiber_target_g: int = 0
    day_type: str | None = None
    day_type_label: str | None = None


class ProfileOut(ProfileUpdate):
    goal: FitnessGoal = "maintain"
    direction: ProfileDirection = "healthy"
    fitness_goals: list[FitnessSubGoal] = Field(default_factory=list)
    taste_prefs: list[str] = Field(default_factory=list)
    allergens: list[str] = Field(default_factory=list)
    dietary_restrictions: list[str] = Field(default_factory=list)
    medical_notes: str | None = None
    daily_calorie_target: int | None = None
    protein_target_g: int | None = None
    fitness_scene: Literal["home", "gym"] | None = None
    chronic_tags: list[str] | None = Field(default_factory=list)
    training_days_per_week: int | None = None


class ProfileResponse(BaseModel):
    profile: ProfileOut | None = None
    targets: NutritionTargets | None = None
    # 档案仍是补建的通用参考值（前端提示按实际修改）。
    initial: bool = False


MealType = Literal["breakfast", "lunch", "dinner", "snack"]


class MealEstimateDraft(BaseModel):
    """拍照记餐估算草稿（前端确认/改份量后随 /meals 提交）。"""

    dish_name: str = Field(min_length=1, max_length=80)
    calories_kcal: float = Field(ge=0, le=5000)
    protein_g: float = Field(default=0, ge=0, le=500)
    carbs_g: float = Field(default=0, ge=0, le=1000)
    fat_g: float = Field(default=0, ge=0, le=1000)


class MealLogCreate(BaseModel):
    recipe_id: int | None = None
    dish_name: str | None = Field(default=None, max_length=80)
    estimated: MealEstimateDraft | None = None
    meal_type: MealType = "lunch"
    servings: float = Field(default=1, gt=0, le=20)
    eaten_at: datetime | None = None
    calories_kcal: int | None = Field(default=None, ge=0, le=5000)
    protein_g: float | None = Field(default=None, ge=0, le=500)
    weight_g: float | None = Field(default=None, ge=0, le=5000)
    carbs_g: float | None = Field(default=None, ge=0, le=1000)
    fat_g: float | None = Field(default=None, ge=0, le=1000)
    fiber_g: float | None = Field(default=None, ge=0, le=300)
    added_sugar_g: float | None = Field(default=None, ge=0, le=1000)
    sodium_mg: float | None = Field(default=None, ge=0, le=20000)
    gi_value: int | None = Field(default=None, ge=0, le=150)
    purine_level: Literal["low", "medium", "high"] | None = None
    purine_mg: float | None = Field(default=None, ge=0, le=20000)
    image_url: str | None = Field(default=None, max_length=500)
    food_groups: list[str] | None = Field(default=None, max_length=12)
    source: Literal["manual", "voice", "ocr", "photo", "video", "recipe"] | None = None


class MealLogUpdate(BaseModel):
    """PATCH 一条饮食记录：只传要改的字段，服务端重算风险提示。"""

    dish_name: str | None = Field(default=None, min_length=1, max_length=80)
    meal_type: MealType | None = None
    servings: float | None = Field(default=None, gt=0, le=20)
    eaten_at: datetime | None = None
    calories_kcal: int | None = Field(default=None, ge=0, le=5000)
    protein_g: float | None = Field(default=None, ge=0, le=500)
    weight_g: float | None = Field(default=None, ge=0, le=5000)
    carbs_g: float | None = Field(default=None, ge=0, le=1000)
    fat_g: float | None = Field(default=None, ge=0, le=1000)
    fiber_g: float | None = Field(default=None, ge=0, le=300)
    added_sugar_g: float | None = Field(default=None, ge=0, le=1000)
    sodium_mg: float | None = Field(default=None, ge=0, le=20000)
    gi_value: int | None = Field(default=None, ge=0, le=150)
    purine_level: Literal["low", "medium", "high"] | None = None
    purine_mg: float | None = Field(default=None, ge=0, le=20000)
    image_url: str | None = Field(default=None, max_length=500)
    food_groups: list[str] | None = Field(default=None, max_length=12)


class MealLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    recipe_id: int | None = None
    dish_name: str | None = None
    source: str
    meal_type: str
    servings: float
    eaten_at: datetime
    calories_kcal: int
    protein_g: float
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
    food_groups: list[str] = Field(default_factory=list)
    risk_flags: list[dict] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def title(self) -> str:
        return self.dish_name or ""


class ProgressBucketOut(BaseModel):
    consumed: float
    target: float | None = None
    remaining: float | None = None


class DailyProgressOut(BaseModel):
    date: date
    calories: ProgressBucketOut
    protein_g: ProgressBucketOut
    meal_count: int
    meals: list[MealLogOut] = Field(default_factory=list)
    carbs_g: ProgressBucketOut | None = None
    fat_g: ProgressBucketOut | None = None
    fiber_g: ProgressBucketOut | None = None
    balance: dict | None = None
    warnings: list[dict] = Field(default_factory=list)
    burned_kcal: float = 0.0
    adjusted_calories: ProgressBucketOut | None = None
    adjusted_protein_g: ProgressBucketOut | None = None
    day_type: str | None = None
    day_type_label: str | None = None
    chronic_tags: list[str] = Field(default_factory=list)
    limits: dict | None = None
    medical_disclaimer: str | None = None
    reference_profile: bool = False
    reference_profile_note: str | None = None


class ExerciseLogCreate(BaseModel):
    exercise_name: str = Field(min_length=1, max_length=80)
    duration_minutes: float = Field(default=0, ge=0, le=1440)
    intensity: Literal["low", "medium", "high"] = "medium"
    calories_burned: float | None = Field(default=None, ge=0, le=5000)
    note: str | None = Field(default=None, max_length=200)
    logged_at: datetime | None = None


class ExerciseLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    exercise_name: str
    duration_minutes: float
    intensity: str
    calories_burned: float
    note: str | None = None
    logged_at: datetime


class WeightLogCreate(BaseModel):
    weight_kg: float = Field(ge=25, le=300)
    recorded_at: datetime | None = None


class WeightLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    weight_kg: float
    recorded_at: datetime


class WeightPoint(BaseModel):
    date: date
    weight_kg: float


class WeightHistoryOut(BaseModel):
    records: list[WeightLogOut] = Field(default_factory=list)
    trend: list[WeightPoint] = Field(default_factory=list)
    latest_weight_kg: float | None = None
    previous_weight_kg: float | None = None
    change_kg: float | None = None
    trend_direction: Literal["up", "down", "stable"] | None = None
    target_weight_kg: float | None = None
    distance_to_target_kg: float | None = None


class RecipeGenerateRequest(BaseModel):
    ingredients: list[str] = Field(default_factory=list, max_length=30)
    extra_ingredients: list[str] = Field(default_factory=list, max_length=30)
    # None / 省略 = 跟随档案；"none" = 这次不按健身目标（仍保留过敏、忌口和慢病约束）。
    goal: FitnessGoal | Literal["none"] | None = None
    cuisine: str | None = Field(default=None, max_length=30)
    servings: int | None = Field(default=None, ge=1, le=10)


class RecipeCustomUpdate(BaseModel):
    """PATCH 自定义菜谱：只传要改的字段，合并后按 RecipeDraft 再做完整校验。"""

    title: str | None = None
    description: str | None = None
    ingredients: list[dict] | None = None
    steps: list[str] | None = None
    time_minutes: int | None = None
    difficulty: str | None = None
    servings: int | None = None
    calories_kcal: int | None = None
    protein_g: float | None = None
    carbs_g: float | None = None
    fat_g: float | None = None
    goal_tags: list[FitnessGoal] | None = None


class FavoriteToggleRequest(BaseModel):
    favorite: bool | None = None
    note: str | None = Field(default=None, max_length=300)
    group_name: str | None = Field(default=None, max_length=30)


class FavoriteUpdate(BaseModel):
    note: str | None = Field(default=None, max_length=300)
    group_name: str | None = Field(default=None, max_length=30)


class FavoriteGroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=30)
