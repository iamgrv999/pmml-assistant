from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import update
from app.models.session import Session

class SessionRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_public_id(self, public_id: str) -> Session | None:
        stmt = select(Session).where(Session.public_session_id == public_id)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def create(self, session: Session) -> Session:
        self.db.add(session)
        await self.db.flush()
        return session

    async def update(self, session: Session) -> Session:
        await self.db.flush()
        return session
