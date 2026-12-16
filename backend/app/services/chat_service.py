import json
from dataclasses import asdict
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.message import Message
from app.schemas.chat import ChatRequest, ChatResponse, Source, EscalationHint, Action
from app.providers.base import AIProvider, ProviderRequest
from app.services.session_service import SessionService
from app.services.security_service import check_injection, sanitize_message
from app.repositories.message import MessageRepository
from app.utils.ids import generate_message_id
from app.utils.time import utcnow
from app.config import Settings
from app.services.booking_service import booking_action_for
from app.services.escalation_action_service import escalation_action_for
from app.services.query_router import apply_execution, booking_action_allowed, execute_query_route

class ChatService:
    def __init__(self, db: AsyncSession, settings: Settings, provider: AIProvider):
        self.db = db
        self.settings = settings
        self.provider = provider
        self.session_service = SessionService(db, settings)
        self.repo = MessageRepository(db)

    async def process_chat(self, request: ChatRequest) -> ChatResponse:
        session = await self.session_service.get_session(request.sessionId)
        await self.session_service.validate_session(session)
        await self.session_service.refresh_activity(session)

        safe_text = sanitize_message(request.message)
        is_injected, pattern = check_injection(safe_text)

        now = utcnow()
        user_msg = Message(
            public_message_id=generate_message_id(),
            session_id=session.id,
            role="user",
            content=safe_text,
            created_at=now
        )
        await self.repo.create(user_msg)
        await self.db.commit()

        if is_injected:
            bot_msg = Message(
                public_message_id=generate_message_id(),
                session_id=session.id,
                role="assistant",
                content="I'm sorry, but I cannot process that request.",
                answer_status="blocked",
                created_at=utcnow()
            )
            await self.repo.create(bot_msg)
            await self.db.commit()
            return ChatResponse(
                sessionId=session.public_session_id,
                messageId=bot_msg.public_message_id,
                answer=bot_msg.content,
                answerStatus="blocked",
                createdAt=bot_msg.created_at
            )

        recent_msgs = await self.repo.get_recent_by_session(session.id, self.settings.MAX_CONTEXT_MESSAGES)
        has_prior_assistant_response = any(m.role == "assistant" for m in recent_msgs)
        history = [{"role": m.role, "content": m.content} for m in recent_msgs if m.role in ["user", "assistant"]]

        provider_req = ProviderRequest(
            message=safe_text,
            history=history,
            language=request.language,
            session_id=session.public_session_id,
            page_url=str(request.pageContext.url) if request.pageContext and request.pageContext.url else None,
            page_title=request.pageContext.title if request.pageContext else None
        )

        execution = await execute_query_route(safe_text, self.settings)
        apply_execution(execution, provider_req)
        resp = await self.provider.answer(provider_req)

        sources_list = [asdict(source) for source in resp.sources] if resp.sources else None
        booking_action = (
            booking_action_for(safe_text, self.settings)
            if booking_action_allowed(execution.decision.route, safe_text)
            else None
        )
        cms_action_data = execution.action
        cms_action = (
            Action(
                type="event" if execution.decision.route == "events" else execution.decision.route,
                label=cms_action_data[0],
                url=cms_action_data[1],
                external=True,
            )
            if cms_action_data
            else None
        )
        escalation_action = escalation_action_for(safe_text, allow_semantic=has_prior_assistant_response,)
        # print("ESCALATION SIGNAL:",
        #     resp.escalation_recommended,
        #     resp.escalation_reason,
        # )
        if (resp.escalation_recommended and escalation_action is None):
            escalation_action = Action(
                type="escalation",
                label="Contact PMML Support",
                url=None,
                external=False,
            )
        bot_msg = Message(
            public_message_id=generate_message_id(),
            session_id=session.id,
            role="assistant",
            content=resp.answer,
            answer_status=resp.status,
            sources_json=json.dumps(sources_list) if sources_list else None,
            provider_name=resp.provider_metadata.get("provider"),
            latency_ms=resp.provider_metadata.get("latency_ms"),
            created_at=utcnow()
        )
        await self.repo.create(bot_msg)
        
        # Check repeated not_found
        escalation = EscalationHint(recommended=resp.escalation_recommended, reason=resp.escalation_reason)
        if not escalation.recommended:
            recent_after = await self.repo.get_recent_by_session(session.id, 5)
            not_found_count = sum(1 for m in recent_after if m.role == "assistant" and m.answer_status == "not_found")
            if not_found_count >= 3:
                escalation.recommended = True
                escalation.reason = "Repeated unknown answers"

        await self.db.commit()

        return ChatResponse(
            sessionId=session.public_session_id,
            messageId=bot_msg.public_message_id,
            answer=resp.answer,
            answerStatus=resp.status,
            # sources=sources_list or [],
            sources=[],
            actions=[
                action
                for action in (
                    booking_action,
                    cms_action,
                    escalation_action
                )
                if action
            ] or None,
            escalation=escalation,
            createdAt=bot_msg.created_at
        )
