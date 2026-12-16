from pydantic import BaseModel, Field, EmailStr, model_validator
from typing import Literal
from datetime import datetime

VALID_CATEGORIES = [
    "Visitor Information", "Tickets", "Museum", "Library and Archives", 
    "Events", "Website Support", "Other", "Planetarium", "Research"
]

class CreateEscalationRequest(BaseModel):
    sessionId: str
    subject: str = Field(min_length=5, max_length=150)
    category: str
    description: str = Field(min_length=10, max_length=4000)
    contactEmail: EmailStr | None = None
    contactPhone: str | None = None
    includeTranscript: bool = False
    privacyConsent: Literal[True]

    @model_validator(mode='after')
    def validate_contact(self) -> 'CreateEscalationRequest':
        if not self.contactEmail and not self.contactPhone:
            raise ValueError("At least one contact method (email or phone) is required")
        if self.category not in VALID_CATEGORIES:
            raise ValueError(f"Category must be one of {VALID_CATEGORIES}")
        return self

class EscalationResponse(BaseModel):
    escalationId: str
    sessionId: str
    status: str
    message: str
    createdAt: datetime
