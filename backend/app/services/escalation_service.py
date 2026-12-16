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
import logging

logger = logging.getLogger(__name__)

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
        logger.info(
            "escalation_created id=%s category=%s",
            created.public_escalation_id,
            created.category,
        )
        await self.db.commit()

        transcript_text = None
        if request.includeTranscript:
            safe_transcript = await self.transcript_service.get_safe_transcript(session)
            transcript_text = self.transcript_service.format_transcript_for_email(safe_transcript)

        try:
            await self.notifier.notify(created, transcript_text)
            logger.info(
                "escalation_notification_sent id=%s",
                created.public_escalation_id,)
            await self.repo.update_notification_status(created.id, "sent")
        except Exception as e:
            logger.error(
                "escalation_notification_failed id=%s error=%s",
                created.public_escalation_id,
                str(e),)
            await self.repo.update_notification_status(created.id, "failed", str(e))

        await self.db.commit()
        return EscalationResponse(
            escalationId=created.public_escalation_id,
            sessionId=session.public_session_id,
            status="submitted",
            message="Your escalation has been submitted successfully.",
            createdAt=created.created_at
        )
