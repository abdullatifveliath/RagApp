"""Pydantic models = the API contract the frontend relies on."""

from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

# Deliberately loose: one "@" with something on each side and a dot in the domain.
# Emails are stored lowercase so "Ann@x.com" and "ann@x.com" are the same account.
Email = Annotated[
    str,
    Field(max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
    AfterValidator(lambda v: v.strip().lower()),
]


class RegisterRequest(BaseModel):
    email: Email
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    created_at: datetime
    is_admin: bool


class AdminUserOut(UserOut):
    num_documents: int
    num_conversations: int


class AuthOut(BaseModel):
    token: str  # send as "Authorization: Bearer <token>"
    user: UserOut


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    size_bytes: int
    status: str
    num_chunks: int
    error: str | None
    created_at: datetime


class Source(BaseModel):
    """One retrieved chunk, shown to the user as a citation."""

    index: int  # the [n] number Claude cites
    document_id: str
    filename: str
    page: int | None
    text: str
    score: float


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    sources: list[Source] | None
    created_at: datetime


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    created_at: datetime


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None
    # Restrict retrieval to these documents; None = search all ready documents.
    document_ids: list[str] | None = None
