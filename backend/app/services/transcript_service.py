from sqlalchemy.ext.asyncio import AsyncSession
from app.models.session import Session
from app.repositories.message import MessageRepository

class TranscriptService:
    def __init__(self, db: AsyncSession):
        self.repo = MessageRepository(db)

    async def get_safe_transcript(self, session: Session) -> list[dict]:
        messages = await self.repo.get_by_session(session.id)
        transcript = []
        for msg in messages:
            if msg.role in ["user", "assistant"]:
                transcript.append({
                    "id": msg.public_message_id,
                    "role": msg.role,
                    "content": msg.content,
                    "created_at": msg.created_at.isoformat()
                })
        return transcript

    def format_transcript_for_email(self, transcript: list[dict]) -> str:
        lines = []
        for msg in transcript:
            role_str = "User" if msg["role"] == "user" else "Chatbot"
            lines.append(f"[{msg['created_at']}] {role_str}: {msg['content']}")
        return "\n\n".join(lines)
