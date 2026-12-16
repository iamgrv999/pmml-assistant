import logging
import aiosmtplib
from email.message import EmailMessage
from typing import Protocol
from app.models.escalation import Escalation
from app.config import Settings

logger = logging.getLogger(__name__)

class NotificationError(Exception):
    pass

class NotificationProvider(Protocol):
    async def notify(self, escalation: Escalation, transcript_text: str | None) -> None: ...

class LogNotificationProvider(NotificationProvider):
    async def notify(self, escalation: Escalation, transcript_text: str | None) -> None:
        logger.info(f"Escalation submitted. Ref: {escalation.public_escalation_id}, Session: {escalation.session_id}, Category: {escalation.category}")
        logger.debug(f"Subject: {escalation.subject}, Description: {escalation.description}")

class SMTPNotificationProvider(NotificationProvider):
    def __init__(self, settings: Settings):
        self.settings = settings

    async def notify(self, escalation: Escalation, transcript_text: str | None) -> None:
        try:
            msg = EmailMessage()
            msg['Subject'] = f"Support Escalation [{escalation.public_escalation_id}]: {escalation.subject}"
            msg['From'] = self.settings.SMTP_FROM_EMAIL
            msg['To'] = self.settings.SUPPORT_TEAM_EMAIL
            
            contact_info = []
            if escalation.contact_email: contact_info.append(f"Email: {escalation.contact_email}")
            if escalation.contact_phone: contact_info.append(f"Phone: {escalation.contact_phone}")
            contact_str = " | ".join(contact_info) if contact_info else "No contact provided"

            body = (
                f"New Support Escalation\n"
                f"========================\n"
                f"ID: {escalation.public_escalation_id}\n"
                f"Category: {escalation.category}\n"
                f"Contact: {contact_str}\n\n"
                f"Description:\n{escalation.description}\n\n"
            )

            if transcript_text:
                body += f"Chat Transcript:\n----------------\n{transcript_text}\n"

            msg.set_content(body)

            port = self.settings.SMTP_PORT or 587
            implicit_tls = port == 465
            await aiosmtplib.send(
                msg,
                hostname=self.settings.SMTP_HOST,
                port=port,
                username=self.settings.SMTP_USER or None,
                password=self.settings.SMTP_PASSWORD or None,
                use_tls=implicit_tls,
                start_tls=self.settings.SMTP_USE_TLS and not implicit_tls,
            )
        except Exception as e:
            logger.error(f"Failed to send email notification: {e}")
            raise NotificationError(str(e))

def create_notification_provider(settings: Settings) -> NotificationProvider:
    if settings.SUPPORT_NOTIFICATION_MODE == "smtp":
        return SMTPNotificationProvider(settings)
    return LogNotificationProvider()
