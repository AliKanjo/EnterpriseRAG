"""Request and response shapes of the HTTP API."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.rag.schemas import RagAnswer

Role = Literal["admin", "employee"]
Visibility = Literal["company", "department", "restricted"]
DocumentStatus = Literal["active", "superseded"]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- users and departments ----------

class DepartmentOut(ORMModel):
    id: int
    name: str


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)


class UserOut(ORMModel):
    id: int
    email: str
    full_name: str
    role: Role
    department_id: int | None
    is_active: bool
    created_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=100)
    password: str = Field(max_length=200)
    role: Role = "employee"
    department_id: int | None = None


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=100)
    role: Role | None = None
    department_id: int | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, max_length=200)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


# ---------- documents ----------

class DocumentOut(ORMModel):
    id: str
    filename: str
    department_id: int
    visibility: Visibility
    effective_date: str | None
    status: DocumentStatus
    processing_status: str
    processing_error: str | None
    chunk_count: int
    size_bytes: int
    created_at: datetime
    updated_at: datetime


class DocumentUpdate(BaseModel):
    status: DocumentStatus | None = None
    effective_date: str | None = None
    visibility: Visibility | None = None
    department_id: int | None = None


class AccessGrants(BaseModel):
    user_ids: list[int] = Field(default_factory=list, max_length=500)
    department_ids: list[int] = Field(default_factory=list, max_length=100)


# ---------- chat ----------

class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    department: str | None = Field(default=None, max_length=50)  # optional: search one department only
    conversation_id: str | None = Field(default=None, max_length=36)


class ChatResponse(BaseModel):
    conversation_id: str
    message_id: int
    answer: RagAnswer


class MessageOut(ORMModel):
    id: int
    role: str
    content: str
    answer: dict | None
    created_at: datetime


class ConversationOut(ORMModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class FeedbackIn(BaseModel):
    rating: Literal[-1, 1]
    comment: str | None = Field(default=None, max_length=1000)


# ---------- admin ----------

class AuditLogOut(ORMModel):
    id: int
    actor_id: int | None
    actor_email: str | None = None
    action: str
    target_type: str | None
    target_id: str | None
    details: dict | None
    created_at: datetime
