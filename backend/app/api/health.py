from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from app.dependencies import get_db, get_ai_provider
from app.providers.base import AIProvider

router = APIRouter()

@router.get("/health")
async def health():
    return {"status": "ok", "service": "pmml-chatbot-api", "version": "0.1.0"}

@router.get("/ready")
async def ready(db: AsyncSession = Depends(get_db), provider: AIProvider = Depends(get_ai_provider)):
    try:
        await db.execute(text("SELECT 1"))
        db_status = "available"
    except Exception:
        db_status = "unavailable"

    provider_status = "ready" if await provider.readiness() else "not_ready"

    return {"status": "ready", "database": db_status, "provider": getattr(provider, "settings", None).AI_PROVIDER if hasattr(provider, "settings") else "unknown"}
