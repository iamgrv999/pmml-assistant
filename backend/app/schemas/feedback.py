from pydantic import BaseModel, Field
from typing import Literal
from datetime import datetime

class FeedbackRequest(BaseModel):
    sessionId: str
    messageId: str
    rating: Literal["helpful", "not_helpful"]
    comment: str | None = Field(default=None, max_length=1000)

class FeedbackResponse(BaseModel):
    id: int
    createdAt: datetime
    message: str
