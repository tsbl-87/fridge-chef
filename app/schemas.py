"""Pydantic 请求 / 响应模型（T-09 起）。"""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator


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
