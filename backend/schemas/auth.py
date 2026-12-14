from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: "UserOut"


Akses = list[Literal["bisnis", "operasional"]]


class UserOut(BaseModel):
    id: int
    username: str
    email: str | None
    role: str
    akses: list[str] = ["bisnis", "operasional"]
    izin: dict[str, str] = {}
    is_active: bool
    last_login: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=100)
    email: str | None = None
    password: str = Field(..., min_length=6)
    role: str = Field("viewer", pattern="^(superadmin|staff|viewer)$")
    akses: Akses = Field(default_factory=lambda: ["bisnis", "operasional"], min_length=1)


class UserUpdate(BaseModel):
    email: str | None = None
    role: str | None = Field(None, pattern="^(superadmin|staff|viewer)$")
    akses: Akses | None = Field(None, min_length=1)
    is_active: bool | None = None


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str = Field(..., min_length=6)


class ResetPasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=6)


class AuditLogOut(BaseModel):
    id: int
    user_id: int | None
    username_snapshot: str | None
    action: str
    resource_type: str | None
    resource_id: str | None
    detail: dict | None
    ip_address: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


TokenResponse.model_rebuild()
