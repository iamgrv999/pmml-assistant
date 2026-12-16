# Code Review Snapshot

This document contains the exact, un-truncated contents of 25 key files across the PMML AI Chatbot repository for code review.

---

## 1. `docker-compose.yml`

```yaml
version: "3.9"

services:
  api:
    build:
      context: ./backend
      dockerfile: Dockerfile
    container_name: pmml-chatbot-api
    env_file: .env
    environment:
      - APP_ENV=development
      - DATABASE_URL=sqlite+aiosqlite:////data/pmml_chatbot.db
      - WIDGET_API_BASE_URL=http://localhost:8000
      - KNOWLEDGE_BASE_PATH=/app/knowledge/sample
    ports:
      - "8000:8000"
    volumes:
      # Mount source for hot-reload in development
      - ./backend/app:/app/app:ro
      - ./backend/migrations:/app/migrations:ro
      - ./knowledge/sample:/app/knowledge/sample:ro
      - pmml-data:/data
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 10s
    restart: unless-stopped

  widget:
    image: node:22-alpine
    container_name: pmml-chatbot-widget
    working_dir: /app
    command: sh -c "npm ci && npm run dev -- --host 0.0.0.0"
    ports:
      - "5173:5173"
    volumes:
      - ./widget:/app
      # Exclude node_modules from host mount
      - /app/node_modules
    environment:
      - VITE_API_BASE_URL=http://localhost:8000
    depends_on:
      api:
        condition: service_healthy
    restart: unless-stopped

volumes:
  pmml-data:
    driver: local
```

---

## 2. `.env.example`

```env
# =============================================================
# PMML AI Chatbot — Environment Variables
# Copy to .env and fill in values before running.
# Never commit .env to source control.
# =============================================================

# ── Application ───────────────────────────────────────────────
APP_NAME=PMML AI Chatbot API
APP_ENV=development
APP_HOST=0.0.0.0
APP_PORT=8000
APP_LOG_LEVEL=INFO
APP_BASE_URL=http://localhost:8000

# ── AI Provider ───────────────────────────────────────────────
# Options: mock | bedrock
# Use 'mock' for local development (no AWS credentials required).
AI_PROVIDER=mock
KNOWLEDGE_BASE_PATH=

# ── CORS ──────────────────────────────────────────────────────
# Comma-separated list of allowed origins.
CORS_ALLOWED_ORIGINS=http://localhost:5173,http://localhost:8000,https://pmml.gov.in
CORS_ALLOW_CREDENTIALS=false

# ── Database ──────────────────────────────────────────────────
# Local: SQLite (default). Production: PostgreSQL.
DATABASE_URL=sqlite+aiosqlite:///./pmml_chatbot.db
# Production example:
# DATABASE_URL=postgresql+asyncpg://user:password@host:5432/pmml_chatbot

# ── Session ───────────────────────────────────────────────────
SESSION_TTL_MINUTES=30
MAX_CONTEXT_MESSAGES=10
MAX_MESSAGE_LENGTH=2000
MAX_REQUEST_BYTES=16384

# ── Rate Limiting ─────────────────────────────────────────────
RATE_LIMIT_REQUESTS=30
RATE_LIMIT_WINDOW_SECONDS=60

# ── AWS / Bedrock (leave empty for mock mode) ─────────────────
AWS_REGION=
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
AWS_SESSION_TOKEN=

BEDROCK_MODEL_ID=
# Or use cross-region inference profile:
BEDROCK_INFERENCE_PROFILE_ARN=
BEDROCK_KNOWLEDGE_BASE_ID=
BEDROCK_GUARDRAIL_ID=
BEDROCK_GUARDRAIL_VERSION=DRAFT
BEDROCK_NUMBER_OF_RESULTS=5
BEDROCK_TEMPERATURE=0.1
BEDROCK_MAX_TOKENS=700

# ── Support / Escalation Notification ────────────────────────
# Options: log | smtp
SUPPORT_NOTIFICATION_MODE=log
SUPPORT_EMAIL_TO=
SUPPORT_EMAIL_FROM=
SMTP_HOST=
SMTP_PORT=587
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_USE_TLS=true

# ── Data Retention / Privacy ──────────────────────────────────
TRANSCRIPT_RETENTION_DAYS=90
# Set false to avoid storing client IPs (privacy-preserving default)
STORE_CLIENT_IP=false
REDACT_SENSITIVE_DATA=true

# ── Widget Defaults ───────────────────────────────────────────
# These values are served by /ready and used in the demo page.
WIDGET_API_BASE_URL=http://localhost:8000
WIDGET_TITLE=Ask PMML
WIDGET_WELCOME_MESSAGE=Hello! How can I help you with PMML information today?
WIDGET_PRIMARY_COLOR=#052356
WIDGET_ACCENT_COLOR=#f37021

# ── Security ──────────────────────────────────────────────────
# Random string used to hash visitor IDs before storage
SESSION_HMAC_SECRET=change-me-to-a-long-random-string
```

---

## 3. `backend/pyproject.toml`

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "pmml-chatbot-api"
version = "0.1.0"
description = "PMML AI Chatbot FastAPI Backend"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.115.0",
    "uvicorn[standard]>=0.30.0",
    "pydantic-settings>=2.4.0",
    "sqlalchemy[asyncio]>=2.0.0",
    "aiosqlite>=0.20.0",
    "alembic>=1.13.0",
    "boto3>=1.35.0",
    "httpx>=0.27.0",
    "python-multipart>=0.0.9",
    "aiosmtplib>=3.0.0",
    "email-validator>=2.2.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.3.0",
    "pytest-asyncio>=0.24.0",
    "httpx>=0.27.0",
    "ruff>=0.6.0",
    "coverage[toml]>=7.6.0",
    "moto[bedrock-runtime]>=5.0.0",
]

[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B", "SIM"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]

[tool.coverage.run]
source = ["app"]
omit = ["tests/*"]
```

---

## 4. `backend/Dockerfile`

```dockerfile
FROM python:3.12-slim as builder

WORKDIR /install

COPY pyproject.toml ./
RUN pip install --no-cache-dir --prefix=/install .

FROM python:3.12-slim

RUN useradd --create-home appuser
USER appuser

WORKDIR /home/appuser/app

COPY --from=builder /install /usr/local

COPY --chown=appuser:appuser app/ ./app/
COPY --chown=appuser:appuser alembic.ini ./
COPY --chown=appuser:appuser migrations/ ./migrations/

EXPOSE 8000

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 2"]
```

---

## 5. `backend/app/main.py`

```python
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from app.config import get_settings
from app.database.engine import create_all_tables
from app.logging_config import setup_logging
from app.api.health import router as health_router
from app.api.sessions import router as sessions_router
from app.api.chat import router as chat_router
from app.api.escalations import router as escalations_router
from app.api.feedback import router as feedback_router
from app.providers.factory import create_provider
from app.utils.error import make_error

settings = get_settings()

@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging(settings.APP_LOG_LEVEL)
    await create_all_tables()
    create_provider(settings)
    yield

app = FastAPI(title=settings.APP_NAME, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ALLOWED_ORIGINS,
    allow_credentials=settings.CORS_ALLOW_CREDENTIALS,
    allow_methods=["*"],
    allow_headers=["*"],
)

class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.headers.get("content-length"):
            size = int(request.headers["content-length"])
            if size > settings.MAX_REQUEST_BYTES:
                return JSONResponse(status_code=413, content={"detail": "Request too large"})
        return await call_next(request)

class CorrelationIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        correlation_id = request.headers.get("X-Correlation-ID", str(uuid.uuid4()))
        request.state.correlation_id = correlation_id
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id
        return response

app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(CorrelationIdMiddleware)

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    correlation_id = getattr(request.state, "correlation_id", "unknown")
    err = make_error("VALIDATION_ERROR", "Invalid request body", correlation_id, exc.errors())
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=err)

@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    correlation_id = getattr(request.state, "correlation_id", "unknown")
    err = make_error("INTERNAL_ERROR", "An unexpected error occurred", correlation_id)
    return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=err)

app.include_router(health_router)
app.include_router(sessions_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
app.include_router(escalations_router, prefix="/api/v1")
app.include_router(feedback_router, prefix="/api/v1")
```

---

## 6. `backend/app/config.py`

```python
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import model_validator
from functools import lru_cache

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False)
    
    APP_NAME: str = "pmml-chatbot-api"
    APP_ENV: str = "development"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    APP_LOG_LEVEL: str = "INFO"
    APP_BASE_URL: str = "http://localhost:8000"
    
    AI_PROVIDER: str = "mock"
    KNOWLEDGE_BASE_PATH: str | None = None
    
    CORS_ALLOWED_ORIGINS: list[str] = ["*"]
    CORS_ALLOW_CREDENTIALS: bool = True
    
    DATABASE_URL: str = "sqlite+aiosqlite:///./pmml_chatbot.db"
    SESSION_TTL_MINUTES: int = 60
    MAX_CONTEXT_MESSAGES: int = 10
    MAX_MESSAGE_LENGTH: int = 2000
    MAX_REQUEST_BYTES: int = 1048576
    
    RATE_LIMIT_REQUESTS: int = 60
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    
    AWS_REGION: str | None = None
    BEDROCK_KNOWLEDGE_BASE_ID: str | None = None
    BEDROCK_MODEL_ID: str | None = None
    
    SUPPORT_NOTIFICATION_MODE: str = "log"
    SMTP_HOST: str | None = None
    SMTP_PORT: int | None = None
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM_EMAIL: str | None = None
    SUPPORT_TEAM_EMAIL: str | None = None
    
    TRANSCRIPT_RETENTION_DAYS: int = 30
    STORE_CLIENT_IP: bool = False
    REDACT_SENSITIVE_DATA: bool = True
    
    WIDGET_PRIMARY_COLOR: str = "#052356"
    WIDGET_SECONDARY_COLOR: str = "#f37021"

    @model_validator(mode='after')
    def validate_bedrock(self) -> 'Settings':
        if self.AI_PROVIDER == 'bedrock':
            if not all([self.AWS_REGION, self.BEDROCK_KNOWLEDGE_BASE_ID, self.BEDROCK_MODEL_ID]):
                raise ValueError("Bedrock provider requires AWS_REGION, BEDROCK_KNOWLEDGE_BASE_ID, and BEDROCK_MODEL_ID")
        return self

@lru_cache
def get_settings() -> Settings:
    return Settings()
```

---

## 7. `backend/app/providers/base.py`

```python
from dataclasses import dataclass, field
from typing import Protocol

@dataclass(slots=True)
class Source:
    title: str
    url: str | None = None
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
```

---

## 8. `backend/app/providers/factory.py`

```python
from app.config import Settings
from app.providers.base import AIProvider
from app.providers.mock_provider import MockProvider
from app.providers.bedrock_provider import BedrockProvider

_provider_instance: AIProvider | None = None

def create_provider(settings: Settings) -> AIProvider:
    global _provider_instance
    if _provider_instance is not None:
        return _provider_instance
        
    if settings.AI_PROVIDER == "mock":
        _provider_instance = MockProvider(settings)
    elif settings.AI_PROVIDER == "bedrock":
        _provider_instance = BedrockProvider(settings)
    else:
        raise ValueError(f"Unknown AI provider: {settings.AI_PROVIDER}")
        
    return _provider_instance
```

---

## 9. `backend/app/providers/mock_provider.py`

```python
import asyncio
from pathlib import Path
from app.config import Settings
from app.providers.base import AIProvider, ProviderRequest, ProviderResponse, Source

class MockProvider(AIProvider):
    def __init__(self, settings: Settings):
        self.settings = settings
        self.knowledge = {}
        self._load_knowledge()

    def _load_knowledge(self):
        if self.settings.KNOWLEDGE_BASE_PATH:
            knowledge_dir = Path(self.settings.KNOWLEDGE_BASE_PATH)
        else:
            # Fallback path calculation based on repository structure
            repo_root = Path(__file__).resolve().parent.parent.parent.parent
            knowledge_dir = repo_root / "knowledge" / "sample"
            
        if not knowledge_dir.exists():
            return
            
        topics = {
            "museum": ["museum", "sangrahalaya", "gallery", "galleries", "ticket", "tickets", "admission", "entry", "book", "booking", "exhibition"],
            "visitor": ["timing", "timings", "hours", "open", "visit", "visiting", "location", "directions", "how to reach", "address", "parking", "accessibility"],
            "library": ["library", "book", "books", "catalogue", "opac", "rare", "reading", "membership"],
            "archives": ["archive", "archives", "digital", "research", "records", "manuscript", "documents"],
            "planetarium": ["planetarium", "nehru planetarium", "show", "astronomy", "sky", "stars", "space"],
            "contact": ["contact", "phone", "email", "address", "telephone", "reach"],
            "about": ["about", "pmml", "prime minister", "prime ministers", "history", "teen murti"]
        }
        
        for topic, keywords in topics.items():
            self.knowledge[topic] = {"keywords": keywords, "content": f"Sample information about {topic} at PMML.", "sources": [Source(title=f"{topic.title()} Info", url="https://pmml.gov.in")]}

    async def answer(self, request: ProviderRequest) -> ProviderResponse:
        await asyncio.sleep(0.3)
        msg = request.message.lower()
        matched_topic = None
        
        for topic, data in self.knowledge.items():
            if any(kw in msg for kw in data["keywords"]):
                matched_topic = topic
                break
                
        if not matched_topic:
            for past_msg in reversed(request.history):
                past_text = past_msg.get("content", "").lower()
                for topic, data in self.knowledge.items():
                    if any(kw in past_text for kw in data["keywords"]):
                        matched_topic = topic
                        break
                if matched_topic:
                    break

        meta = {"provider": "mock", "mode": "demo", "note": "Sample content - not production data"}

        if matched_topic:
            ans = f"This is mock info about {matched_topic}. For real details, please visit the official PMML website."
            return ProviderResponse(
                answer=ans,
                status="answered",
                sources=self.knowledge[matched_topic]["sources"],
                provider_metadata=meta
            )
        else:
            return ProviderResponse(
                answer="I couldn't find information regarding your query.",
                status="not_found",
                escalation_recommended=True,
                escalation_reason="No relevant approved content was found.",
                provider_metadata=meta
            )

    async def readiness(self) -> bool:
        return True
```

---

## 10. `backend/app/providers/bedrock_provider.py`

```python
import time
import json
import boto3
from botocore.exceptions import ClientError, ReadTimeoutError
from app.config import Settings
from app.providers.base import AIProvider, ProviderRequest, ProviderResponse, Source

class BedrockProvider(AIProvider):
    def __init__(self, settings: Settings):
        self.settings = settings
        self.kb_client = boto3.client('bedrock-agent-runtime', region_name=settings.AWS_REGION)
        self.model_client = boto3.client('bedrock-runtime', region_name=settings.AWS_REGION)

    async def answer(self, request: ProviderRequest) -> ProviderResponse:
        start_time = time.time()
        meta = {"provider": "bedrock"}
        try:
            # 1. Retrieve
            retrieve_resp = self.kb_client.retrieve(
                knowledgeBaseId=self.settings.BEDROCK_KNOWLEDGE_BASE_ID,
                retrievalQuery={'text': request.message},
                retrievalConfiguration={'vectorSearchConfiguration': {'numberOfResults': 5}}
            )
            
            results = retrieve_resp.get('retrievalResults', [])
            if not results:
                return ProviderResponse("I couldn't find an answer to your question in my knowledge base.", "not_found", provider_metadata=meta)
                
            sources = []
            context_texts = []
            for res in results:
                score = res.get('score', 0)
                if score < 0.3: continue
                loc = res.get('location', {})
                uri = loc.get('s3Location', {}).get('uri') or loc.get('webLocation', {}).get('url') or "Unknown"
                sources.append(Source(title=f"Doc: {uri}", url=uri, excerpt=res['content']['text'][:100]))
                context_texts.append(res['content']['text'])
                
            if not context_texts:
                return ProviderResponse("I couldn't find highly relevant information.", "not_found", provider_metadata=meta)
                
            context_str = "\n\n".join(context_texts)
            system_prompt = "You are the PMML AI Chatbot. Answer the user based ONLY on the provided context."
            user_msg = f"<context>\n{context_str}\n</context>\n\nUser Question: {request.message}"

            # 2. Converse
            conv_resp = self.model_client.converse(
                modelId=self.settings.BEDROCK_MODEL_ID,
                messages=[{'role': 'user', 'content': [{'text': user_msg}]}],
                system=[{'text': system_prompt}]
            )
            
            answer = conv_resp['output']['message']['content'][0]['text']
            meta['latency_ms'] = int((time.time() - start_time) * 1000)
            
            return ProviderResponse(answer=answer, status="answered", sources=sources, provider_metadata=meta)

        except ClientError as e:
            return ProviderResponse("An error occurred connecting to the AI provider.", "error", provider_metadata=meta)
            
    async def readiness(self) -> bool:
        try:
            # Simple check
            self.model_client.list_foundation_models()
            return True
        except Exception:
            return False
```

---

## 11. `backend/app/services/chat_service.py`

```python
import json
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.message import Message
from app.schemas.chat import ChatRequest, ChatResponse, Source, EscalationHint
from app.providers.base import AIProvider, ProviderRequest
from app.services.session_service import SessionService
from app.services.security_service import check_injection, sanitize_message
from app.repositories.message import MessageRepository
from app.utils.ids import generate_message_id
from app.utils.time import utcnow
from app.config import Settings

class ChatService:
    def __init__(self, db: AsyncSession, settings: Settings, provider: AIProvider):
        self.db = db
        self.settings = settings
        self.provider = provider
        self.session_service = SessionService(db, settings)
        self.repo = MessageRepository(db)

    async def process_chat(self, request: ChatRequest) -> ChatResponse:
        session = await self.session_service.get_session(request.sessionId)
        await self.session_service.validate_session(session)
        await self.session_service.refresh_activity(session)

        safe_text = sanitize_message(request.message)
        is_injected, pattern = check_injection(safe_text)

        now = utcnow()
        user_msg = Message(
            public_message_id=generate_message_id(),
            session_id=session.id,
            role="user",
            content=safe_text,
            created_at=now
        )
        await self.repo.create(user_msg)
        await self.db.commit()

        if is_injected:
            bot_msg = Message(
                public_message_id=generate_message_id(),
                session_id=session.id,
                role="assistant",
                content="I'm sorry, but I cannot process that request.",
                answer_status="blocked",
                created_at=utcnow()
            )
            await self.repo.create(bot_msg)
            await self.db.commit()
            return ChatResponse(
                sessionId=session.public_session_id,
                messageId=bot_msg.public_message_id,
                answer=bot_msg.content,
                answerStatus="blocked",
                createdAt=bot_msg.created_at
            )

        recent_msgs = await self.repo.get_recent_by_session(session.id, self.settings.MAX_CONTEXT_MESSAGES)
        history = [{"role": m.role, "content": m.content} for m in recent_msgs if m.role in ["user", "assistant"]]

        provider_req = ProviderRequest(
            message=safe_text,
            history=history,
            language=request.language,
            session_id=session.public_session_id,
            page_url=str(request.pageContext.url) if request.pageContext and request.pageContext.url else None,
            page_title=request.pageContext.title if request.pageContext else None
        )

        resp = await self.provider.answer(provider_req)

        sources_list = [s.__dict__ for s in resp.sources] if resp.sources else None
        bot_msg = Message(
            public_message_id=generate_message_id(),
            session_id=session.id,
            role="assistant",
            content=resp.answer,
            answer_status=resp.status,
            sources_json=json.dumps(sources_list) if sources_list else None,
            provider_name=resp.provider_metadata.get("provider"),
            latency_ms=resp.provider_metadata.get("latency_ms"),
            created_at=utcnow()
        )
        await self.repo.create(bot_msg)
        
        # Check repeated not_found
        escalation = EscalationHint(recommended=resp.escalation_recommended, reason=resp.escalation_reason)
        if not escalation.recommended:
            recent_after = await self.repo.get_recent_by_session(session.id, 5)
            not_found_count = sum(1 for m in recent_after if m.role == "assistant" and m.answer_status == "not_found")
            if not_found_count >= 3:
                escalation.recommended = True
                escalation.reason = "Repeated unknown answers"

        await self.db.commit()

        return ChatResponse(
            sessionId=session.public_session_id,
            messageId=bot_msg.public_message_id,
            answer=resp.answer,
            answerStatus=resp.status,
            sources=resp.sources,
            escalation=escalation,
            createdAt=bot_msg.created_at
        )
```

---

## 12. `backend/app/services/session_service.py`

```python
import hashlib
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.schemas.session import CreateSessionRequest
from app.models.session import Session
from app.utils.ids import generate_session_id
from app.utils.time import utcnow, session_expires_at, is_expired
from app.repositories.session import SessionRepository
from app.config import Settings

class SessionService:
    def __init__(self, db: AsyncSession, settings: Settings):
        self.db = db
        self.repo = SessionRepository(db)
        self.settings = settings

    def _hash_visitor_id(self, visitor_id: str | None) -> str | None:
        if not visitor_id:
            return None
        salt = "pmml-chatbot-salt"
        return hashlib.sha256(f"{visitor_id}{salt}".encode()).hexdigest()

    async def create_session(self, request: CreateSessionRequest) -> Session:
        now = utcnow()
        session = Session(
            public_session_id=generate_session_id(),
            visitor_id_hash=self._hash_visitor_id(request.visitorId),
            language=request.language,
            initial_page_url=request.pageUrl,
            initial_page_title=request.pageTitle,
            status="active",
            created_at=now,
            last_activity_at=now,
            expires_at=session_expires_at(now, self.settings.SESSION_TTL_MINUTES)
        )
        created = await self.repo.create(session)
        await self.db.commit()
        return created

    async def get_session(self, public_session_id: str) -> Session | None:
        return await self.repo.get_by_public_id(public_session_id)

    async def validate_session(self, session: Session | None) -> None:
        if not session or is_expired(session.expires_at) or session.status in ["expired", "ended"]:
            raise HTTPException(status_code=404, detail="Session not found or expired")

    async def refresh_activity(self, session: Session) -> Session:
        now = utcnow()
        session.last_activity_at = now
        session.expires_at = session_expires_at(now, self.settings.SESSION_TTL_MINUTES)
        updated = await self.repo.update(session)
        await self.db.commit()
        return updated

    async def end_session(self, session: Session) -> None:
        session.status = "ended"
        session.ended_at = utcnow()
        await self.repo.update(session)
        await self.db.commit()
```

---

## 13. `backend/app/services/escalation_service.py`

```python
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.escalation import Escalation
from app.schemas.escalation import CreateEscalationRequest, EscalationResponse
from app.repositories.escalation import EscalationRepository
from app.services.transcript_service import TranscriptService
from app.services.notification_service import create_notification_provider
from app.services.session_service import SessionService
from app.utils.ids import generate_escalation_id
from app.utils.time import utcnow
from app.config import Settings

class EscalationService:
    def __init__(self, db: AsyncSession, settings: Settings):
        self.db = db
        self.settings = settings
        self.repo = EscalationRepository(db)
        self.session_service = SessionService(db, settings)
        self.transcript_service = TranscriptService(db)
        self.notifier = create_notification_provider(settings)

    async def create_escalation(self, request: CreateEscalationRequest) -> EscalationResponse:
        session = await self.session_service.get_session(request.sessionId)
        await self.session_service.validate_session(session)

        now = utcnow()
        escalation = Escalation(
            public_escalation_id=generate_escalation_id(now),
            session_id=session.id,
            subject=request.subject,
            category=request.category,
            description=request.description,
            contact_email=str(request.contactEmail) if request.contactEmail else None,
            contact_phone=request.contactPhone,
            include_transcript=request.includeTranscript,
            privacy_consent=request.privacyConsent,
            created_at=now,
            updated_at=now
        )
        
        created = await self.repo.create(escalation)
        await self.db.commit()

        transcript_text = None
        if request.includeTranscript:
            safe_transcript = await self.transcript_service.get_safe_transcript(session)
            transcript_text = self.transcript_service.format_transcript_for_email(safe_transcript)

        try:
            await self.notifier.notify(created, transcript_text)
            await self.repo.update_notification_status(created.id, "sent")
        except Exception as e:
            await self.repo.update_notification_status(created.id, "failed", str(e))

        await self.db.commit()
        return EscalationResponse(
            escalationId=created.public_escalation_id,
            sessionId=session.public_session_id,
            status="submitted",
            message="Your escalation has been submitted successfully.",
            createdAt=created.created_at
        )
```

---

## 14. `backend/app/services/notification_service.py`

```python
import logging
import aiosmtplib
from email.message import EmailMessage
from typing import Protocol
from app.models.escalation import Escalation
from app.config import Settings

logger = logging.getLogger(__name__)

class NotificationError(Exception):
    pass

class NotificationProvider(Protocol):
    async def notify(self, escalation: Escalation, transcript_text: str | None) -> None: ...

class LogNotificationProvider(NotificationProvider):
    async def notify(self, escalation: Escalation, transcript_text: str | None) -> None:
        logger.info(f"Escalation submitted. Ref: {escalation.public_escalation_id}, Session: {escalation.session_id}, Category: {escalation.category}")
        logger.debug(f"Subject: {escalation.subject}, Description: {escalation.description}")

class SMTPNotificationProvider(NotificationProvider):
    def __init__(self, settings: Settings):
        self.settings = settings

    async def notify(self, escalation: Escalation, transcript_text: str | None) -> None:
        try:
            msg = EmailMessage()
            msg['Subject'] = f"Support Escalation [{escalation.public_escalation_id}]: {escalation.subject}"
            msg['From'] = self.settings.SMTP_FROM_EMAIL
            msg['To'] = self.settings.SUPPORT_TEAM_EMAIL
            
            contact_info = []
            if escalation.contact_email: contact_info.append(f"Email: {escalation.contact_email}")
            if escalation.contact_phone: contact_info.append(f"Phone: {escalation.contact_phone}")
            contact_str = " | ".join(contact_info) if contact_info else "No contact provided"

            body = (
                f"New Support Escalation\n"
                f"========================\n"
                f"ID: {escalation.public_escalation_id}\n"
                f"Category: {escalation.category}\n"
                f"Contact: {contact_str}\n\n"
                f"Description:\n{escalation.description}\n\n"
            )

            if transcript_text:
                body += f"Chat Transcript:\n----------------\n{transcript_text}\n"

            msg.set_content(body)

            await aiosmtplib.send(
                msg,
                hostname=self.settings.SMTP_HOST,
                port=self.settings.SMTP_PORT,
                username=self.settings.SMTP_USER,
                password=self.settings.SMTP_PASSWORD,
                use_tls=True
            )
        except Exception as e:
            logger.error(f"Failed to send email notification: {e}")
            raise NotificationError(str(e))

def create_notification_provider(settings: Settings) -> NotificationProvider:
    if settings.SUPPORT_NOTIFICATION_MODE == "smtp":
        return SMTPNotificationProvider(settings)
    return LogNotificationProvider()
```

---

## 15. `backend/app/database/engine.py`

```python
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.config import get_settings
from app.database.base import Base

settings = get_settings()

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.APP_LOG_LEVEL == "DEBUG",
    future=True
)

AsyncSessionLocal = async_sessionmaker(
    engine, 
    expire_on_commit=False,
    autoflush=False
)

async def create_all_tables():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
```

---

## 16. `backend/app/api/chat.py`

```python
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.dependencies import get_db, get_ai_provider, rate_limit, get_settings
from app.config import Settings
from app.providers.base import AIProvider
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.chat_service import ChatService

router = APIRouter(prefix="/chat", tags=["Chat"])

@router.post("", response_model=ChatResponse, dependencies=[Depends(rate_limit)])
async def chat(request: ChatRequest, db: AsyncSession = Depends(get_db), provider: AIProvider = Depends(get_ai_provider), settings: Settings = Depends(get_settings)):
    svc = ChatService(db, settings, provider)
    return await svc.process_chat(request)
```

---

## 17. `backend/app/api/sessions.py`

```python
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.dependencies import get_db, get_settings
from app.config import Settings
from app.schemas.session import CreateSessionRequest, SessionResponse, SessionDetailResponse
from app.services.session_service import SessionService
from app.repositories.message import MessageRepository

router = APIRouter(prefix="/sessions", tags=["Sessions"])

@router.post("", response_model=SessionResponse, status_code=201)
async def create_session(request: CreateSessionRequest, db: AsyncSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    svc = SessionService(db, settings)
    session = await svc.create_session(request)
    return {"sessionId": session.public_session_id, "createdAt": session.created_at, "expiresAt": session.expires_at, "status": session.status}

@router.get("/{session_id}", response_model=SessionDetailResponse)
async def get_session(session_id: str, db: AsyncSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    svc = SessionService(db, settings)
    session = await svc.get_session(session_id)
    await svc.validate_session(session)
    
    msg_repo = MessageRepository(db)
    messages = await msg_repo.get_by_session(session.id)
    msg_summaries = [{"messageId": m.public_message_id, "role": m.role, "content": m.content, "createdAt": m.created_at} for m in messages]
    
    return {"sessionId": session.public_session_id, "createdAt": session.created_at, "expiresAt": session.expires_at, "status": session.status, "messages": msg_summaries}

@router.delete("/{session_id}")
async def end_session(session_id: str, db: AsyncSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    svc = SessionService(db, settings)
    session = await svc.get_session(session_id)
    await svc.validate_session(session)
    await svc.end_session(session)
    return {"message": "Session ended"}
```

---

## 18. `backend/app/api/escalations.py`

```python
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.dependencies import get_db, get_settings
from app.config import Settings
from app.schemas.escalation import CreateEscalationRequest, EscalationResponse
from app.services.escalation_service import EscalationService

router = APIRouter(prefix="/escalations", tags=["Escalations"])

@router.post("", response_model=EscalationResponse, status_code=201)
async def create_escalation(request: CreateEscalationRequest, db: AsyncSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    svc = EscalationService(db, settings)
    return await svc.create_escalation(request)
```

---

## 19. `widget/package.json`

```json
{
  "name": "pmml-chatbot-widget",
  "version": "0.1.0",
  "description": "PMML AI Chatbot embeddable widget",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "vite build",
    "preview": "vite preview",
    "test": "vitest run",
    "test:ui": "vitest --ui",
    "test:watch": "vitest"
  },
  "dependencies": {
    "i18next": "^23.16.0"
  },
  "devDependencies": {
    "vite": "^5.4.0",
    "vitest": "^2.1.0",
    "@vitest/ui": "^2.1.0",
    "jsdom": "^25.0.0",
    "@testing-library/dom": "^10.4.0"
  }
}
```

---

## 20. `widget/vite.config.js`

```javascript
import { defineConfig } from 'vite';

export default defineConfig({
  build: {
    lib: {
      entry: 'src/index.js',
      name: 'PMMLChatbot',
      fileName: 'pmml-chatbot',
      formats: ['iife'],
    },
    rollupOptions: {
      output: {
        assetFileNames: 'pmml-chatbot.[ext]',
      },
    },
    cssCodeSplit: false,
    outDir: 'dist',
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./tests/setup.js'],
  },
});
```

---

## 21. `widget/src/index.js`

```javascript
import { initI18n } from './i18n.js';
import { Widget } from './widget.js';

let widgetInstance = null;

async function init(config = {}) {
  if (widgetInstance) {
    console.warn('PMMLChatbot: already initialized');
    return widgetInstance;
  }
  
  if (!config.apiBaseUrl) {
    console.error('PMMLChatbot: apiBaseUrl is required');
    return null;
  }
  
  const finalConfig = {
    title: 'Ask PMML',
    welcomeMessage: 'Hello! How can I help you with PMML information today?',
    language: 'en',
    position: 'bottom-right',
    primaryColor: '#052356',
    accentColor: '#f37021',
    privacyUrl: 'https://pmml.gov.in/privacy-policy',
    supportCategories: [
      'Visitor Information', 'Tickets', 'Museum', 'Library and Archives',
      'Events', 'Website Support', 'Planetarium', 'Research', 'Other'
    ],
    ...config,
  };
  
  await initI18n(finalConfig.language);
  widgetInstance = new Widget(finalConfig);
  widgetInstance.mount();
  return widgetInstance;
}

function autoInit() {
  const script = document.currentScript || 
    document.querySelector('script[data-pmml-chatbot]');
  if (!script) return;
  if (!script.hasAttribute('data-pmml-chatbot')) return;
  
  const config = {};
  if (script.dataset.apiBaseUrl) config.apiBaseUrl = script.dataset.apiBaseUrl;
  if (script.dataset.title) config.title = script.dataset.title;
  if (script.dataset.language) config.language = script.dataset.language;
  if (script.dataset.position) config.position = script.dataset.position;
  
  init(config);
}

window.PMMLChatbot = { init };

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', autoInit);
} else {
  autoInit();
}
```

---

## 22. `widget/src/api-client.js`

```javascript
const MAX_RETRIES = 2;
const RETRY_DELAY_MS = 1000;

export class ApiClient {
  constructor(baseUrl) {
    this.baseUrl = baseUrl.replace(/\/$/, '');
  }

  async _fetch(path, options = {}) {
    let retries = 0;
    while (true) {
      try {
        const response = await fetch(`${this.baseUrl}${path}`, {
          ...options,
          headers: {
            'Content-Type': 'application/json',
            ...(options.headers || {})
          }
        });
        
        if (!response.ok) {
          const errorText = await response.text();
          throw new Error(`API Error ${response.status}: ${errorText}`, { cause: response.status });
        }
        
        return await response.json();
      } catch (error) {
        if (error.cause >= 400 && error.cause < 600) {
          throw error;
        }
        if (retries >= MAX_RETRIES) {
          throw new Error(`Network error after ${MAX_RETRIES} retries: ${error.message}`);
        }
        retries++;
        await new Promise(r => setTimeout(r, RETRY_DELAY_MS));
      }
    }
  }

  async createSession({ visitorId, language, pageUrl, pageTitle }) {
    return this._fetch('/api/v1/sessions', {
      method: 'POST',
      body: JSON.stringify({ visitorId, language, pageUrl, pageTitle })
    });
  }

  async sendMessage({ sessionId, message, language, pageContext }) {
    return this._fetch(`/api/v1/sessions/${sessionId}/messages`, {
      method: 'POST',
      body: JSON.stringify({ message, language, pageContext })
    });
  }

  async submitEscalation(payload) {
    return this._fetch('/api/v1/escalations', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  }

  async submitFeedback(payload) {
    return this._fetch('/api/v1/feedback', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  }

  async deleteSession(sessionId) {
    return this._fetch(`/api/v1/sessions/${sessionId}`, {
      method: 'DELETE'
    });
  }
}
```

---

## 23. `widget/src/session.js`

```javascript
const VISITOR_KEY = 'pmml-chatbot-visitor-id';
const SESSION_KEY = 'pmml-chatbot-session-id';

export function getOrCreateVisitorId() {
  let visitorId = localStorage.getItem(VISITOR_KEY);
  if (!visitorId) {
    const chars = '0123456789abcdef';
    let hex = '';
    for (let i = 0; i < 8; i++) {
      hex += chars[Math.floor(Math.random() * chars.length)];
    }
    visitorId = `anonymous-${hex}`;
    localStorage.setItem(VISITOR_KEY, visitorId);
  }
  return visitorId;
}

export function getSessionId() {
  return sessionStorage.getItem(SESSION_KEY);
}

export function setSessionId(id) {
  sessionStorage.setItem(SESSION_KEY, id);
}

export function clearSession() {
  sessionStorage.removeItem(SESSION_KEY);
}
```

---

## 24. `widget/src/widget.js`

```javascript
import { t } from './i18n.js';
import { ApiClient } from './api-client.js';
import { getOrCreateVisitorId, getSessionId, setSessionId, clearSession } from './session.js';
import { trapFocus, createLiveRegion, manageFocusOnOpen } from './accessibility.js';
import { safeText, createSafeLink } from './sanitization.js';
import { createEscalationForm } from './escalation-form.js';
import './styles.css';

export class Widget {
  constructor(config) {
    this.config = config;
    this.api = new ApiClient(config.apiBaseUrl);
    this.container = null;
    this.dialog = null;
    this.messagesContainer = null;
    this.isOpen = false;
    this.isSending = false;
    this.cleanupFocus = null;
    this.announce = null;
  }

  mount() {
    this.container = document.createElement('div');
    this.container.className = 'pmml-chatbot-container';
    this.container.style.setProperty('--primary-color', this.config.primaryColor || '#052356');
    this.container.style.setProperty('--accent-color', this.config.accentColor || '#f37021');

    this.createLauncher();
    this.createDialog();
    document.body.appendChild(this.container);

    this.announce = createLiveRegion(this.container);
  }

  createLauncher() {
    this.launcher = document.createElement('button');
    this.launcher.className = 'pmml-chatbot-launcher';
    this.launcher.setAttribute('aria-label', t('widget.open'));
    this.launcher.innerHTML = `<svg viewBox="0 0 24 24" width="24" height="24" stroke="currentColor" stroke-width="2" fill="none"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path></svg>`;
    
    this.launcher.addEventListener('click', () => {
      this.isOpen ? this.close() : this.open();
    });
    
    this.container.appendChild(this.launcher);
  }

  createDialog() {
    this.dialog = document.createElement('div');
    this.dialog.className = 'pmml-chatbot-dialog';
    this.dialog.setAttribute('role', 'dialog');
    this.dialog.setAttribute('aria-modal', 'true');
    this.dialog.setAttribute('aria-label', this.config.title);
    this.dialog.style.display = 'none';

    // Header
    const header = document.createElement('div');
    header.className = 'pmml-chatbot-header';
    
    const title = document.createElement('h2');
    safeText(title, this.config.title);
    header.appendChild(title);

    const closeBtn = document.createElement('button');
    closeBtn.className = 'pmml-chatbot-close';
    closeBtn.setAttribute('aria-label', t('widget.close'));
    closeBtn.innerHTML = '✕';
    closeBtn.addEventListener('click', () => this.close());
    header.appendChild(closeBtn);
    
    this.dialog.appendChild(header);

    // Messages area
    this.messagesContainer = document.createElement('div');
    this.messagesContainer.className = 'pmml-chatbot-messages';
    this.dialog.appendChild(this.messagesContainer);

    // Input area
    this.inputArea = document.createElement('div');
    this.inputArea.className = 'pmml-chatbot-input-area';
    
    this.input = document.createElement('textarea');
    this.input.className = 'pmml-chatbot-input';
    this.input.setAttribute('placeholder', t('widget.placeholder'));
    this.input.setAttribute('aria-label', t('widget.placeholder'));
    this.input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        this.sendMessage(this.input.value);
      }
    });

    const sendBtn = document.createElement('button');
    sendBtn.className = 'pmml-chatbot-send';
    sendBtn.setAttribute('aria-label', t('widget.send'));
    sendBtn.innerHTML = '➤';
    sendBtn.addEventListener('click', () => this.sendMessage(this.input.value));

    this.inputArea.appendChild(this.input);
    this.inputArea.appendChild(sendBtn);
    this.dialog.appendChild(this.inputArea);

    this.container.appendChild(this.dialog);

    // Initial greeting
    this.addMessage(this.config.welcomeMessage, 'assistant');

    this.dialog.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') this.close();
    });
  }

  open() {
    this.isOpen = true;
    this.dialog.style.display = 'flex';
    this.launcher.setAttribute('aria-expanded', 'true');
    this.cleanupFocus = manageFocusOnOpen(this.dialog, this.launcher);
    const trapCleanup = trapFocus(this.dialog);
    this.focusTrapCleanup = trapCleanup;
  }

  close() {
    this.isOpen = false;
    this.dialog.style.display = 'none';
    this.launcher.setAttribute('aria-expanded', 'false');
    if (this.cleanupFocus) this.cleanupFocus();
    if (this.focusTrapCleanup) this.focusTrapCleanup();
  }

  addMessage(text, role) {
    const msgEl = document.createElement('div');
    msgEl.className = `pmml-chatbot-message pmml-chatbot-${role}`;
    const textEl = document.createElement('div');
    textEl.className = 'pmml-chatbot-bubble';
    safeText(textEl, text);
    msgEl.appendChild(textEl);
    this.messagesContainer.appendChild(msgEl);
    this.scrollToBottom();
    if (role === 'assistant') {
      this.announce(text);
    }
  }

  setLoading(isLoading) {
    if (isLoading) {
      this.loadingEl = document.createElement('div');
      this.loadingEl.className = 'pmml-chatbot-message pmml-chatbot-assistant pmml-chatbot-loading';
      this.loadingEl.innerHTML = '<div class="pmml-chatbot-dots"><span></span><span></span><span></span></div>';
      this.messagesContainer.appendChild(this.loadingEl);
      this.scrollToBottom();
    } else if (this.loadingEl) {
      this.loadingEl.remove();
      this.loadingEl = null;
    }
  }

  scrollToBottom() {
    this.messagesContainer.scrollTop = this.messagesContainer.scrollHeight;
  }

  async ensureSession() {
    let sessionId = getSessionId();
    if (!sessionId) {
      const visitorId = getOrCreateVisitorId();
      const session = await this.api.createSession({
        visitorId,
        language: this.config.language,
        pageUrl: window.location.href,
        pageTitle: document.title
      });
      sessionId = session.id;
      setSessionId(sessionId);
    }
    return sessionId;
  }

  async sendMessage(text) {
    if (!text.trim() || this.isSending) return;
    
    this.addMessage(text, 'user');
    this.input.value = '';
    this.isSending = true;
    this.setLoading(true);

    try {
      const sessionId = await this.ensureSession();
      const response = await this.api.sendMessage({
        sessionId,
        message: text,
        language: this.config.language,
        pageContext: { url: window.location.href }
      });
      this.addMessage(response.text, 'assistant');
    } catch (error) {
      this.addMessage(t('widget.error'), 'assistant');
    } finally {
      this.setLoading(false);
      this.isSending = false;
      this.input.focus();
    }
  }

  clearChat() {
    clearSession();
    this.messagesContainer.innerHTML = '';
    this.addMessage(this.config.welcomeMessage, 'assistant');
  }

  destroy() {
    if (this.container) {
      this.container.remove();
    }
  }
}
```

---

## 25. `widget/src/escalation-form.js`

```javascript
import { t } from './i18n.js';

export function createEscalationForm(container, callbacks) {
  const form = document.createElement('form');
  form.className = 'pmml-chatbot-escalation-form';

  const title = document.createElement('h3');
  title.textContent = t('escalation.title');
  form.appendChild(title);

  const desc = document.createElement('p');
  desc.textContent = t('escalation.description');
  form.appendChild(desc);

  // Subject
  const subjectLabel = document.createElement('label');
  subjectLabel.textContent = t('escalation.subject');
  const subjectInput = document.createElement('input');
  subjectInput.type = 'text';
  subjectInput.name = 'subject';
  subjectInput.required = true;
  subjectInput.placeholder = t('escalation.subjectPlaceholder');
  subjectLabel.appendChild(subjectInput);
  form.appendChild(subjectLabel);

  // Category
  const categoryLabel = document.createElement('label');
  categoryLabel.textContent = t('escalation.category');
  const categorySelect = document.createElement('select');
  categorySelect.name = 'category';
  const defaultOption = document.createElement('option');
  defaultOption.value = '';
  defaultOption.textContent = t('escalation.selectCategory');
  categorySelect.appendChild(defaultOption);
  
  const categories = t('categories', { returnObjects: true }) || [];
  categories.forEach(cat => {
    const opt = document.createElement('option');
    opt.value = cat;
    opt.textContent = cat;
    categorySelect.appendChild(opt);
  });
  categoryLabel.appendChild(categorySelect);
  form.appendChild(categoryLabel);

  // Description
  const descLabel = document.createElement('label');
  descLabel.textContent = t('escalation.yourQuestion');
  const descInput = document.createElement('textarea');
  descInput.name = 'description';
  descInput.required = true;
  descInput.placeholder = t('escalation.questionPlaceholder');
  descLabel.appendChild(descInput);
  form.appendChild(descLabel);

  // Email
  const emailLabel = document.createElement('label');
  emailLabel.textContent = t('escalation.email');
  const emailInput = document.createElement('input');
  emailInput.type = 'email';
  emailInput.name = 'email';
  emailInput.placeholder = t('escalation.emailPlaceholder');
  emailLabel.appendChild(emailInput);
  form.appendChild(emailLabel);

  // Phone
  const phoneLabel = document.createElement('label');
  phoneLabel.textContent = t('escalation.phone');
  const phoneInput = document.createElement('input');
  phoneInput.type = 'tel';
  phoneInput.name = 'phone';
  phoneInput.placeholder = t('escalation.phonePlaceholder');
  phoneLabel.appendChild(phoneInput);
  form.appendChild(phoneLabel);

  // Include Transcript
  const transcriptLabel = document.createElement('label');
  transcriptLabel.className = 'pmml-chatbot-checkbox-label';
  const transcriptInput = document.createElement('input');
  transcriptInput.type = 'checkbox';
  transcriptInput.name = 'includeTranscript';
  transcriptInput.checked = true;
  const transcriptText = document.createTextNode(' ' + t('escalation.includeTranscript'));
  transcriptLabel.appendChild(transcriptInput);
  transcriptLabel.appendChild(transcriptText);
  form.appendChild(transcriptLabel);

  // Consent
  const consentLabel = document.createElement('label');
  consentLabel.className = 'pmml-chatbot-checkbox-label';
  const consentInput = document.createElement('input');
  consentInput.type = 'checkbox';
  consentInput.name = 'consent';
  consentInput.required = true;
  const consentText = document.createTextNode(' ' + t('escalation.consent'));
  consentLabel.appendChild(consentInput);
  consentLabel.appendChild(consentText);
  form.appendChild(consentLabel);

  // Error message container
  const errorMsg = document.createElement('div');
  errorMsg.className = 'pmml-chatbot-error';
  errorMsg.style.display = 'none';
  form.appendChild(errorMsg);

  // Buttons
  const btnContainer = document.createElement('div');
  btnContainer.className = 'pmml-chatbot-buttons';
  
  const submitBtn = document.createElement('button');
  submitBtn.type = 'submit';
  submitBtn.textContent = t('escalation.submit');
  submitBtn.className = 'pmml-chatbot-btn-primary';
  
  const cancelBtn = document.createElement('button');
  cancelBtn.type = 'button';
  cancelBtn.textContent = t('escalation.cancel');
  cancelBtn.className = 'pmml-chatbot-btn-secondary';
  cancelBtn.onclick = () => callbacks.onCancel();
  
  btnContainer.appendChild(cancelBtn);
  btnContainer.appendChild(submitBtn);
  form.appendChild(btnContainer);

  let isSubmitting = false;

  form.onsubmit = async (e) => {
    e.preventDefault();
    if (isSubmitting) return;

    if (!emailInput.value && !phoneInput.value) {
      errorMsg.textContent = t('escalation.contactRequired');
      errorMsg.style.display = 'block';
      return;
    }
    
    if (!consentInput.checked) {
      errorMsg.textContent = t('escalation.consentRequired');
      errorMsg.style.display = 'block';
      return;
    }

    isSubmitting = true;
    submitBtn.disabled = true;
    submitBtn.textContent = t('escalation.submitting');
    errorMsg.style.display = 'none';

    const data = {
      subject: subjectInput.value,
      category: categorySelect.value,
      description: descInput.value,
      email: emailInput.value,
      phone: phoneInput.value,
      includeTranscript: transcriptInput.checked,
      consent: consentInput.checked
    };

    try {
      await callbacks.onSubmit(data);
    } catch (err) {
      errorMsg.textContent = t('escalation.error');
      errorMsg.style.display = 'block';
      isSubmitting = false;
      submitBtn.disabled = false;
      submitBtn.textContent = t('escalation.submit');
    }
  };

  container.appendChild(form);

  return {
    element: form,
    destroy: () => {
      form.remove();
    }
  };
}
```

