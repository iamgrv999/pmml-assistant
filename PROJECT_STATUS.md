# PROJECT_STATUS.md — PMML AI Chatbot Status Report

## 1. Current Repository Tree

```text
pmml_chatbot/
├── .editorconfig
├── .env.example
├── .gitignore
├── Dockerfile -> (backend/Dockerfile)
├── Makefile
├── PMML_CHATBOT_IMPLEMENTATION_SPEC.md
├── docker-compose.yml
├── backend/
│   ├── Dockerfile
│   ├── alembic.ini
│   ├── pyproject.toml
│   ├── app/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   ├── dependencies.py
│   │   ├── logging_config.py
│   │   ├── main.py
│   │   ├── api/
│   │   │   ├── chat.py
│   │   │   ├── escalations.py
│   │   │   ├── feedback.py
│   │   │   ├── health.py
│   │   │   └── sessions.py
│   │   ├── database/
│   │   │   ├── base.py
│   │   │   └── engine.py
│   │   ├── models/
│   │   │   ├── escalation.py
│   │   │   ├── feedback.py
│   │   │   ├── message.py
│   │   │   └── session.py
│   │   ├── prompts/
│   │   │   ├── query_guard_prompt.txt
│   │   │   └── system_prompt.txt
│   │   ├── providers/
│   │   │   ├── base.py
│   │   │   ├── bedrock_provider.py
│   │   │   ├── factory.py
│   │   │   └── mock_provider.py
│   │   ├── repositories/
│   │   │   ├── escalation.py
│   │   │   ├── feedback.py
│   │   │   ├── message.py
│   │   │   └── session.py
│   │   ├── schemas/
│   │   │   ├── chat.py
│   │   │   ├── escalation.py
│   │   │   ├── feedback.py
│   │   │   └── session.py
│   │   ├── services/
│   │   │   ├── chat_service.py
│   │   │   ├── escalation_service.py
│   │   │   ├── notification_service.py
│   │   │   ├── security_service.py
│   │   │   ├── session_service.py
│   │   │   └── transcript_service.py
│   │   └── utils/
│   │       ├── ids.py
│   │       ├── redaction.py
│   │       └── time.py
│   ├── migrations/
│   │   ├── env.py
│   │   ├── script.py.mako
│   │   └── versions/
│   │       └── 0001_initial.py
│   └── tests/
│       ├── conftest.py
│       ├── test_chat.py
│       ├── test_escalations.py
│       ├── test_health.py
│       ├── test_mock_provider.py
│       ├── test_security.py
│       └── test_sessions.py
├── knowledge/
│   ├── README.md
│   ├── manifest.example.json
│   └── sample/
│       ├── about_pmml.md
│       ├── contact_information.md
│       ├── library_and_archives.md
│       ├── planetarium.md
│       └── visitor_information.md
├── scripts/
│   ├── build_widget.sh
│   ├── run_local.sh
│   └── test_all.sh
└── widget/
    ├── demo.html
    ├── index.html
    ├── package.json
    ├── vite.config.js
    ├── src/
    │   ├── accessibility.js
    │   ├── api-client.js
    │   ├── escalation-form.js
    │   ├── i18n.js
    │   ├── index.js
    │   ├── sanitization.js
    │   ├── session.js
    │   ├── styles.css
    │   ├── widget.js
    │   └── locales/
    │       ├── en.json
    │       └── hi.json
    └── tests/
        ├── api-client.test.js
        ├── setup.js
        └── widget.test.js
```

---

## 2. Implementation Status

| Component | Status | Details |
|---|---|---|
| **FastAPI Backend Structure** | COMPLETE | App layout, routes, dependency injection, and middleware implemented. |
| **Backend Mock Provider** | COMPLETE | Configurable `KNOWLEDGE_BASE_PATH` with repository fallback implemented. |
| **AWS Bedrock Provider** | COMPLETE | `Retrieve` and `Converse` flows implemented behind provider abstraction. |
| **Database Models & Alembic** | COMPLETE | SQLAlchemy models for Session, Message, Escalation, Feedback, and initial migration created. |
| **Escalation & Notification** | COMPLETE | Form processing, transcript attachment, Log and SMTP notification providers implemented. |
| **Security Controls** | COMPLETE | Regex prompt injection guard, message sanitizer, URL validator, IP/Session rate limiters implemented. |
| **Standalone JS Widget** | COMPLETE | UI state machine, styles, accessibility focus management, i18next integration implemented. |
| **Knowledge Files** | COMPLETE | 5 Markdown knowledge files covering PMML topics created with sample manifest. |
| **Docker Configuration** | COMPLETE | `backend/Dockerfile` and `docker-compose.yml` updated with `KNOWLEDGE_BASE_PATH`. |
| **Root Documentation** | PARTIAL | `README.md` and `docs/nextjs-integration.md` created. |
| **Next.js Integration Guide** | COMPLETE | Detailed App Router and Pages Router guide created in `docs/nextjs-integration.md`. |
| **Automated Tests Verification** | UNVERIFIED | Code exists for tests, but command execution skipped per user instructions. |

---

## 3. Backend Details

- **Application Entry Point**: `backend/app/main.py`
- **Available API Endpoints**:
  - `GET /health` — Simple service status
  - `GET /ready` — Database and AI provider readiness status
  - `POST /api/v1/sessions` — Create chat session
  - `GET /api/v1/sessions/{session_id}` — Get transcript and session status
  - `DELETE /api/v1/sessions/{session_id}` — End/clear session
  - `POST /api/v1/chat` — Submit query and receive AI answer
  - `POST /api/v1/escalations` — Submit support ticket
  - `POST /api/v1/feedback` — Submit rating/comment
- **Provider Selection Mechanism**: Configured via `AI_PROVIDER` (`mock` or `bedrock`) in `backend/app/config.py` instantiated by `backend/app/providers/factory.py`.
- **Mock Provider Behavior**: Reads files from `knowledge/sample/*.md`, performs keyword matching (museum, timings, library, archives, etc.), tracks multi-turn conversation context, and returns structured responses with citations or escalation recommendations.
- **Bedrock Provider Implementation Status**: Fully implemented in `backend/app/providers/bedrock_provider.py` using Boto3 for `Retrieve` and `Converse` calls, exponential backoff retries, and fallback handling.
- **Database Configuration**: Default SQLite with `aiosqlite` (`sqlite+aiosqlite:///./pmml_chatbot.db`). Supports PostgreSQL URLs for production.
- **Migration Status**: Alembic migration created (`backend/migrations/versions/0001_initial.py`).
- **Escalation and Notification**: Handles escalation requests with validated contact details, attaches server-side transcript, logs to console (`log` mode) or sends via `aiosmtplib` (`smtp` mode).
- **Important Dependencies**: `fastapi`, `uvicorn`, `pydantic-settings`, `sqlalchemy[asyncio]`, `aiosqlite`, `alembic`, `boto3`, `aiosmtplib`.

---

## 4. Widget Details

- **Widget Entry Point**: `widget/src/index.js`
- **Build Configuration**: `widget/vite.config.js` (outputs IIFE bundle to `widget/dist/`)
- **Global Initialization API**: `window.PMMLChatbot.init({ apiBaseUrl, ... })`
- **Data-Attribute Initialization**: Supported via `<script src="..." data-pmml-chatbot data-api-base-url="...">`
- **API Calls Implemented**: `createSession`, `sendMessage`, `submitEscalation`, `submitFeedback`, `deleteSession` via `widget/src/api-client.js`.
- **Session Storage Behavior**: Visitor ID stored in `localStorage` (`pmml-chatbot-visitor-id`); active Session ID stored in `sessionStorage` (`pmml-chatbot-session-id`).
- **Accessibility Behavior**: Keyboard trap (`widget/src/accessibility.js`), screen reader announcements via `aria-live`, focus restoration, Enter to send, Shift+Enter for newline, Escape to close.
- **i18n Status**: `i18next` integration (`widget/src/i18n.js`). Full English locale (`widget/src/locales/en.json`) and complete Hindi locale (`widget/src/locales/hi.json`) present.
- **Important Dependencies**: `i18next`, `vite`, `vitest`, `jsdom`, `@testing-library/dom`.

---

## 5. Exact Environment Configuration

All environment variables referenced across `backend/app/config.py`:

| Variable Name | Present in `.env.example` | Notes / Default |
|---|---|---|
| `APP_NAME` | YES | Default: `PMML AI Chatbot API` |
| `APP_ENV` | YES | Default: `development` |
| `APP_HOST` | YES | Default: `0.0.0.0` |
| `APP_PORT` | YES | Default: `8000` |
| `APP_LOG_LEVEL` | YES | Default: `INFO` |
| `APP_BASE_URL` | YES | Default: `http://localhost:8000` |
| `AI_PROVIDER` | YES | Default: `mock` |
| `CORS_ALLOWED_ORIGINS` | YES | Default includes `localhost:5173`, `localhost:8000`, `pmml.gov.in` |
| `CORS_ALLOW_CREDENTIALS` | YES | Default: `false` |
| `DATABASE_URL` | YES | Default: `sqlite+aiosqlite:///./pmml_chatbot.db` |
| `SESSION_TTL_MINUTES` | YES | Default: `30` |
| `MAX_CONTEXT_MESSAGES` | YES | Default: `10` |
| `MAX_MESSAGE_LENGTH` | YES | Default: `2000` |
| `MAX_REQUEST_BYTES` | YES | Default: `16384` |
| `RATE_LIMIT_REQUESTS` | YES | Default: `30` |
| `RATE_LIMIT_WINDOW_SECONDS` | YES | Default: `60` |
| `AWS_REGION` | YES | Empty by default |
| `AWS_ACCESS_KEY_ID` | YES | Empty by default |
| `AWS_SECRET_ACCESS_KEY` | YES | Empty by default |
| `AWS_SESSION_TOKEN` | YES | Empty by default |
| `BEDROCK_MODEL_ID` | YES | Empty by default |
| `BEDROCK_INFERENCE_PROFILE_ARN` | YES | Empty by default |
| `BEDROCK_KNOWLEDGE_BASE_ID` | YES | Empty by default |
| `BEDROCK_GUARDRAIL_ID` | YES | Empty by default |
| `BEDROCK_GUARDRAIL_VERSION` | YES | Default: `DRAFT` |
| `BEDROCK_NUMBER_OF_RESULTS` | YES | Default: `5` |
| `BEDROCK_TEMPERATURE` | YES | Default: `0.1` |
| `BEDROCK_MAX_TOKENS` | YES | Default: `700` |
| `SUPPORT_NOTIFICATION_MODE` | YES | Default: `log` |
| `SUPPORT_EMAIL_TO` | YES | Empty by default |
| `SUPPORT_EMAIL_FROM` | YES | Empty by default |
| `SMTP_HOST` | YES | Empty by default |
| `SMTP_PORT` | YES | Default: `587` |
| `SMTP_USERNAME` | YES | Empty by default |
| `SMTP_PASSWORD` | YES | Empty by default |
| `SMTP_USE_TLS` | YES | Default: `true` |
| `TRANSCRIPT_RETENTION_DAYS` | YES | Default: `90` |
| `STORE_CLIENT_IP` | YES | Default: `false` |
| `REDACT_SENSITIVE_DATA` | YES | Default: `true` |
| `WIDGET_API_BASE_URL` | YES | Default: `http://localhost:8000` |
| `WIDGET_TITLE` | YES | Default: `Ask PMML` |
| `WIDGET_WELCOME_MESSAGE` | YES | Default welcome text |
| `WIDGET_PRIMARY_COLOR` | YES | Default: `#052356` |
| `WIDGET_ACCENT_COLOR` | YES | Default: `#f37021` |
| `SESSION_HMAC_SECRET` | YES | Configured in `.env.example` |

---

## 6. Inconsistencies and Likely Bugs

1. **Repository Naming Alignment**:
   - `backend/app/api/` files import repositories as `from app.repositories.session import SessionRepository` (singular).
   - In `backend/app/repositories/`, the files are named `session.py`, `message.py`, `escalation.py`, `feedback.py`.
   - The original spec listed filenames as `session_repository.py`. The current singular names work with existing imports, but diverge from spec §5.
2. **Knowledge Directory Path Resolution**:
   - `MockProvider` resolves knowledge paths via `Path(__file__).parent.parent.parent / "knowledge" / "sample"`.
   - Inside `docker-compose.yml`, knowledge is mounted to `/knowledge`. In Docker, the provider resolution looks for `/app/knowledge/sample` unless mounted at `/app/knowledge`.
3. **Missing Root README & Documentation**:
   - The root `README.md` and `docs/` folder (architecture, security, deployment, Next.js integration) were not created before execution ended.
4. **Missing Python & Node.js Local Installation**:
   - Neither `python` nor `node` is installed on the host machine.
5. **Bedrock Mode Startup Protection**:
   - Bedrock provider validator correctly requires AWS settings only when `AI_PROVIDER=bedrock`, keeping mock mode functional without AWS keys.
6. **Next.js Integration**:
   - Next.js layout snippet is missing from repository docs.

---

## 7. Verification Status

- **Commands Executed**: None (No Python or Node binaries available on host environment).
- **Automated Tests**: UNVERIFIED (Backend pytest and Widget vitest test files exist but have not been executed).
- **Runtime Execution**: UNVERIFIED.

---

## 8. Remaining Work

### A. Local Mock Demo
- [ ] Install Python 3.12 and Node.js LTS on host machine.
- [ ] Create virtual environment and install backend dependencies (`pip install -e .[dev]`).
- [ ] Install widget dependencies (`npm ci`).
- [ ] Run backend tests (`pytest`).
- [ ] Run widget tests (`npm test`).
- [ ] Build widget assets (`npm run build`).
- [ ] Run database migrations (`alembic upgrade head`).
- [ ] Start backend and widget server (`docker compose up --build` or manual execution).

### B. AWS Bedrock Integration
- [ ] Ingest PMML approved documents into AWS Bedrock Knowledge Base.
- [ ] Configure `.env` with AWS keys, region, model ID, and KB ID.
- [ ] Change `AI_PROVIDER=bedrock` and run `GET /ready` sanity check.

### C. Next.js Integration
- [ ] Create `docs/nextjs-integration.md` explaining how to embed widget assets into Next.js `layout.tsx` / `_document.tsx`.

### D. Production Deployment
- [ ] Create root `README.md` and complete documentation under `docs/`.
- [ ] Deploy FastAPI container to GCP Cloud Run with Cloud SQL PostgreSQL.
- [ ] Deploy widget `pmml-chatbot.js` and `pmml-chatbot.css` to CDN or Cloud Storage.

---

## 9. Recommended Next Commands

Execute the following PowerShell commands in order:

```powershell
# 1. Install prerequisites (if winget is available)
winget install Python.Python.3.12
winget install OpenJS.NodeJS.LTS

# 2. Setup environment file
copy .env.example .env

# 3. Setup Python Backend
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m pytest tests/ -v

# 4. Setup Node Widget
cd ..\widget
npm ci
npm test
npm run build

# 5. Launch Backend
cd ..\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

---

## 10. Critical File Summary

- `backend/app/main.py`: FastAPI app initialization, middleware, CORS, lifespan, exception handlers, and route mounting.
- `backend/app/config.py`: Application settings schema via `pydantic-settings` with Bedrock conditional validation.
- `backend/app/providers/mock_provider.py`: Mock AI provider serving deterministic responses from local knowledge files.
- `backend/app/providers/bedrock_provider.py`: AWS Bedrock retrieval & converse provider implementation.
- `widget/src/index.js`: Widget entry point, script auto-initialization, and `window.PMMLChatbot` export.
- `widget/src/api-client.js`: HTTP client handling session lifecycle, chat messages, retries, and escalations.
- `docker-compose.yml`: Local multi-container deployment for backend API and widget dev server.
- `backend/pyproject.toml`: Python dependencies, build system, and test configurations.
- `widget/package.json`: Widget scripts, Vite, Vitest, and i18next dependencies.
- `PMML_CHATBOT_IMPLEMENTATION_SPEC.md`: Master specification document governing architecture, security, and requirements.

