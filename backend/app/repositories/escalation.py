from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import update
from app.models.escalation import Escalation

class EscalationRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(self, escalation: Escalation) -> Escalation:
        self.db.add(escalation)
        await self.db.flush()
        return escalation

    async def update_notification_status(self, escalation_id: int, status: str, error: str | None = None) -> None:
        stmt = update(Escalation).where(Escalation.id == escalation_id).values(notification_status=status, notification_error=error)
        await self.db.execute(stmt)
        await self.db.flush()
