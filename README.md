# PMML AI Chatbot

A standalone, embeddable AI chatbot widget and Python FastAPI backend for the Prime Ministers' Museum & Library (PMML) website.

---

## 1. Prerequisites

- **Python**: 3.12+
- **Node.js**: 22+ (LTS)
- **Docker & Docker Compose** (Optional for containerized setup)

---

## 2. Windows PowerShell Installation Commands

If Node.js or Python are not yet installed on your machine, install them via `winget`:

```powershell
# Install Python 3.12 and Node.js 22 LTS
winget install Python.Python.3.12
winget install OpenJS.NodeJS.LTS
```

---

## 3. Backend Setup Commands

```powershell
# Navigate to backend directory
cd backend

# Create virtual environment
py -3.12 -m venv .venv

# Install backend dependencies (without activating virtualenv)
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# Return to repository root
cd ..
```

---

## 4. Widget Setup Commands

```powershell
# Navigate to widget directory
cd widget

# Install Node.js dependencies
npm ci

# Return to repository root
cd ..
```

---

## 5. Migration Command

```powershell
# Initialize configuration
copy .env.example .env

# Run Alembic database migrations
.\backend\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
```

---

## 6. Test Commands

```powershell
# Run backend pytest suite
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/ -v

# Run widget vitest suite
cd widget
npm test
cd ..
```

---

## 7. Mock-Mode Startup Commands

### Option A: Manual Local Startup

```powershell
# Terminal 1 — Backend API (http://localhost:8000)
.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 --app-dir backend

# Terminal 2 — Widget Dev Server (http://localhost:5173)
cd widget
npm run dev
```

### Option B: Docker Compose Startup

```powershell
docker compose up --build
```

---

## 8. Known Limitations

- **Mock Knowledge Scope**: Default responses in `AI_PROVIDER=mock` mode rely on keyword matching across files in `knowledge/sample/`.
- **Bedrock Credentials Required**: Real AI responses require setting `AI_PROVIDER=bedrock` along with valid `AWS_REGION`, `BEDROCK_MODEL_ID`, and `BEDROCK_KNOWLEDGE_BASE_ID` in `.env`.
- **Session Authentication**: MVP identifies sessions by public session ID. Signed tokens are recommended for production transcript protection.

