from dataclasses import dataclass, field
from typing import Protocol

@dataclass(slots=True)
class Source:
    title: str
    url: str | None = None
    documentKey: str | None = None
    sourceType: str | None = None
    excerpt: str | None = None
    document_id: str | None = None

@dataclass(slots=True)
class ProviderRequest:
    message: str
    history: list[dict[str, str]]
    language: str
    session_id: str
    page_url: str | None = None
    page_title: str | None = None
    # Bounded, untrusted PMML CMS data (any CMS route, not only events).
    event_context: str | None = None
    # When CMS context is present, KB retrieval runs only if this is True.
    kb_enabled: bool = True

@dataclass(slots=True)
class ProviderResponse:
    answer: str
    status: str
    sources: list[Source] = field(default_factory=list)
    escalation_recommended: bool = False
    escalation_reason: str | None = None
    provider_metadata: dict = field(default_factory=dict)

class AIProvider(Protocol):
    async def answer(self, request: ProviderRequest) -> ProviderResponse: ...
    async def readiness(self) -> bool: ...
