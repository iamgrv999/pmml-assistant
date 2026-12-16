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
