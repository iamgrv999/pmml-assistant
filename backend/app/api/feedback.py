from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.dependencies import get_db, get_settings
from app.config import Settings
from app.schemas.feedback import FeedbackRequest, FeedbackResponse
from app.models.feedback import Feedback
from app.models.message import Message
from app.services.session_service import SessionService
from app.repositories.feedback import FeedbackRepository
from app.utils.time import utcnow

router = APIRouter(prefix="/feedback", tags=["Feedback"])

@router.post("", response_model=FeedbackResponse, status_code=201)
async def submit_feedback(request: FeedbackRequest, db: AsyncSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    session_svc = SessionService(db, settings)
    session = await session_svc.get_session(request.sessionId)
    await session_svc.validate_session(session)
    
    stmt = select(Message).where(Message.public_message_id == request.messageId, Message.session_id == session.id)
    result = await db.execute(stmt)
    msg = result.scalars().first()
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")

    repo = FeedbackRepository(db)
    feedback = Feedback(session_id=session.id, message_id=msg.id, rating=request.rating, comment=request.comment, created_at=utcnow())
    created = await repo.create(feedback)
    await db.commit()

    return {"id": created.id, "createdAt": created.created_at, "message": "Thank you for your feedback."}
