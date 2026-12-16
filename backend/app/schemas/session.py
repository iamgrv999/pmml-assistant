from pydantic import BaseModel, Field
from datetime import datetime

class CreateSessionRequest(BaseModel):
    visitorId: str | None = None
    language: str = "en"
    pageUrl: str | None = None
    pageTitle: str | None = None

class SessionResponse(BaseModel):
    sessionId: str
    createdAt: datetime
    expiresAt: datetime
    status: str

class MessageSummary(BaseModel):
    messageId: str
    role: str
    content: str
    createdAt: datetime

class SessionDetailResponse(SessionResponse):
    messages: list[MessageSummary] = []
