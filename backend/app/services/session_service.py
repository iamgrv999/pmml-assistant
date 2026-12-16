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
