from pydantic import BaseModel, Field, HttpUrl, field_validator
from typing import Literal
from datetime import datetime
from urllib.parse import urlparse

from app.config import get_settings

class PageContext(BaseModel):
    url: HttpUrl | None = None
    title: str | None = Field(default=None, max_length=512)

class ChatRequest(BaseModel):
    sessionId: str
    message: str = Field(min_length=1, max_length=get_settings().MAX_MESSAGE_LENGTH)
    language: Literal["en", "hi"] = "en"
    pageContext: PageContext | None = None

class Source(BaseModel):
    title: str
    url: str | None = None
    documentKey: str | None = None
    sourceType: str | None = None
    excerpt: str | None = None
    documentId: str | None = None

class Action(BaseModel):
    type: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=200)
    url: str | None = None
    external: bool = False

    @field_validator("url")
    @classmethod
    def validate_url(cls, value):
        if value is None:
            return value
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(
                "Action URL must be an absolute HTTP or HTTPS URL"
            )
        return value

class EscalationHint(BaseModel):
    recommended: bool = False
    reason: str | None = None

class ChatResponse(BaseModel):
    sessionId: str
    messageId: str
    answer: str
    answerStatus: Literal["answered", "not_found", "blocked", "error"]
    sources: list[Source] = []
    actions: list[Action] | None = None
    escalation: EscalationHint = Field(default_factory=EscalationHint)
    createdAt: datetime
