"""Pydantic 请求 / 响应模型（T-09 起）。"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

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
    token_type: str = "bearer"
    user: UserPublic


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
    history: list[ChatHistoryItem] | None = Field(default=None, max_length=20)

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("message 不能为空")
        return value
