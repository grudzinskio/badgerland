"""Request and response models. They also document the API at /docs."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

Role = Literal["user", "admin"]


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    # An email, or a plain username for accounts made with `app.manage create-admin`.
    email: str = Field(min_length=1, max_length=254, description="Email or username")
    password: str = Field(min_length=1, max_length=128)


class User(BaseModel):
    id: int
    email: str
    role: Role
    created_at: datetime
    last_login_at: datetime | None = None


class Token(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="Seconds until the token expires")
    user: User


class RoleUpdate(BaseModel):
    role: Role


class Health(BaseModel):
    status: str
    database: str
