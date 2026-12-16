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
