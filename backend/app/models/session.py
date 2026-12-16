from sqlalchemy import String, Text, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from datetime import datetime
from app.database.base import Base

class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    public_session_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    visitor_id_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    language: Mapped[str] = mapped_column(String(10), default="en")
    initial_page_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    initial_page_title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[datetime]
    last_activity_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    ended_at: Mapped[datetime | None] = mapped_column(nullable=True)
    messages: Mapped[list["Message"]] = relationship("Message", back_populates="session", lazy="selectin")
