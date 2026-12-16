import asyncio
import json
import logging
import queue
import uuid
from dataclasses import asdict, is_dataclass

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from app.dependencies import get_db, get_ai_provider, rate_limit, get_settings
from app.config import Settings
from app.providers.base import AIProvider, ProviderRequest
from app.schemas.chat import ChatRequest, ChatResponse, Action
from app.services.chat_service import ChatService
from app.services.session_service import SessionService
from app.services.security_service import sanitize_message, check_injection
from app.repositories.message import MessageRepository
from app.models.message import Message
from app.utils.ids import generate_message_id
from app.utils.time import utcnow
from app.services.booking_service import booking_action_for
from app.services.escalation_action_service import escalation_action_for
from app.providers.bedrock_provider import STREAM_SENTINEL
from app.services.query_router import apply_execution, booking_action_allowed, execute_query_route

logger = logging.getLogger(__name__)


def serialize_source(source):
    if hasattr(source, "model_dump"):
        return source.model_dump()
    if is_dataclass(source):
        return asdict(source)
    if isinstance(source, dict):
        return source
    return None

router = APIRouter(prefix="/chat", tags=["Chat"])

@router.post("", response_model=ChatResponse, dependencies=[Depends(rate_limit)])
async def chat(request: ChatRequest, db: AsyncSession = Depends(get_db), provider: AIProvider = Depends(get_ai_provider), settings: Settings = Depends(get_settings)):
    svc = ChatService(db, settings, provider)
    return await svc.process_chat(request)


def sse_event(name: str, payload: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(payload, default=str)}\n\n"


@router.post("/stream", dependencies=[Depends(rate_limit)])
async def chat_stream(
    request: ChatRequest,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
    settings: Settings = Depends(get_settings),
):
    async def events():
        session_service = SessionService(db, settings)
        message_repo = MessageRepository(db)
        message_id = str(uuid.uuid4())
        first_delta_sent = False
        failure_stage = "unknown"
        yield sse_event("start", {"sessionId": request.sessionId, "messageId": message_id})

        try:
            session = await session_service.get_session(request.sessionId)
            await session_service.validate_session(session)
            await session_service.refresh_activity(session)

            safe_text = sanitize_message(request.message)
            is_injected, _ = check_injection(safe_text)
            if is_injected:
                blocked_message = Message(
                    public_message_id=generate_message_id(),
                    session_id=session.id,
                    role="user",
                    content=safe_text,
                    created_at=utcnow(),
                )
                await message_repo.create(blocked_message)
                await db.commit()
                yield sse_event("error", {
                    "code": "CONTENT_BLOCKED",
                    "message": "I cannot process that request.",
                    "fallbackPermitted": True,
                })
                return

            user_message = Message(
                public_message_id=generate_message_id(),
                session_id=session.id,
                role="user",
                content=safe_text,
                created_at=utcnow(),
            )
            await message_repo.create(user_message)
            await db.commit()

            recent_msgs = await message_repo.get_recent_by_session(session.id, settings.MAX_CONTEXT_MESSAGES)
            has_prior_assistant_response = any(m.role == "assistant" for m in recent_msgs)
            history = [{"role": m.role, "content": m.content} for m in recent_msgs if m.role in ["user", "assistant"]]
            provider_req = ProviderRequest(
                message=safe_text,
                history=history,
                language=request.language,
                session_id=session.public_session_id,
                page_url=str(request.pageContext.url) if request.pageContext and request.pageContext.url else None,
                page_title=request.pageContext.title if request.pageContext else None,
            )

            execution = await execute_query_route(safe_text, settings)
            apply_execution(execution, provider_req)

            delta_queue = queue.Queue()
            stream_task = asyncio.create_task(provider.stream_answer(provider_req, delta_queue))
            collected_answer = []
            streamed_actions = []
            streamed_sources = []
            final_response = None
            stream_failed = False
            sentinel_received = False

            while True:
                try:
                    item = await asyncio.to_thread(delta_queue.get, True, timeout=0.05)
                except queue.Empty:
                    # A provider task that ended (or raised) without a sentinel must not
                    # leave the stream waiting forever; awaiting it below surfaces errors.
                    if stream_task.done():
                        break
                    if await http_request.is_disconnected():
                        logger.info("bedrock stream disconnected before completion")
                        return
                    continue

                if item is STREAM_SENTINEL:
                    sentinel_received = True
                    break

                if item.get("type") == "delta":
                    text = item.get("text") or ""
                    if text:
                        collected_answer.append(text)
                        first_delta_sent = True
                        yield sse_event("delta", {"text": text})
                elif item.get("type") == "complete":
                    final_response = item.get("response")
                elif item.get("type") == "error":
                    final_response = item.get("response")
                    stream_failed = True

            if not sentinel_received and stream_task.done():
                final_response = await stream_task
            elif not stream_task.done():
                await stream_task

            if hasattr(final_response, "answer"):
                final_response = {
                    "answer": final_response.answer,
                    "status": final_response.status,
                    "sources": final_response.sources,
                    "escalation_recommended": final_response.escalation_recommended,
                    "escalation_reason": final_response.escalation_reason,
                    "provider_metadata": final_response.provider_metadata,
                }
            if not isinstance(final_response, dict):
                final_response = {"answer": "".join(collected_answer), "status": "answered", "sources": [], "provider_metadata": {}}

            if stream_failed or final_response.get("status") == "error":
                metadata = final_response.get("provider_metadata", {})
                logger.info(
                    "bedrock stream provider=%s operation=%s error_category=%s first_delta=%s delta_count=%s elapsed_ms=%s fallback_permitted=%s completion_status=%s",
                    "bedrock", "converse_stream", metadata.get("error_category", "unknown_provider_error"),
                    first_delta_sent, len(collected_answer), metadata.get("latency_ms"), not first_delta_sent,
                    "failed",
                )
                yield sse_event("error", {
                    "code": "STREAM_FAILED",
                    "message": "The response could not be completed. Please try again.",
                    "fallbackPermitted": not first_delta_sent,
                })
                return

            final_answer = final_response.get("answer") or "".join(collected_answer) or ""
            actions = []
            if final_answer:
                booking = (
                    booking_action_for(safe_text, settings)
                    if booking_action_allowed(execution.decision.route, safe_text)
                    else None
                )
                escalation_action = escalation_action_for(safe_text, allow_semantic=has_prior_assistant_response,)
                # print(
                # "STREAM ESCALATION:",
                # final_response.get("escalation_recommended"),
                # final_response.get("escalation_reason"),
                # )
                if (final_response.get("escalation_recommended")
                and escalation_action is None):
                    escalation_action = Action(
                    type="escalation",
                    label="Contact PMML Support",
                    url=None,
                    external=False,
                    )
                if booking:
                    actions.append(booking)

                if execution.action:
                    actions.append(Action(
                        type="event" if execution.decision.route == "events" else execution.decision.route,
                        label=execution.action[0],
                        url=execution.action[1],
                        external=True,
                    ))

                if escalation_action:
                    actions.append(escalation_action)
            sources = [
                serialized
                for source in final_response.get("sources", [])
                if (serialized := serialize_source(source)) is not None
            ] if isinstance(final_response.get("sources"), list) else []

            failure_stage = "database_persistence"
            assistant_message = Message(
                public_message_id=generate_message_id(),
                session_id=session.id,
                role="assistant",
                content=final_answer,
                answer_status=final_response.get("status") or "answered",
                sources_json=json.dumps(sources) if sources else None,
                provider_name=final_response.get("provider_metadata", {}).get("provider"),
                latency_ms=final_response.get("provider_metadata", {}).get("latency_ms"),
                created_at=utcnow(),
            )
            await message_repo.create(assistant_message)
            await db.commit()

            failure_stage = "completion_event_started"
            if actions:
                serialized_actions = []

                for action in actions:
                    if hasattr(action, "model_dump"):
                        serialized_actions.append(action.model_dump())
                    elif is_dataclass(action):
                        serialized_actions.append(asdict(action))
                    elif isinstance(action, dict):
                        serialized_actions.append(action)

                yield sse_event(
                    "actions",
                    {
                        "actions": serialized_actions
                    }
                )
            # if sources:
            #     yield sse_event("sources", {"sources": sources})

            yield sse_event("complete", {
                "answerStatus": final_response.get("status") or "answered",
                "escalation": {"recommended": bool(final_response.get("escalation_recommended")), "reason": final_response.get("escalation_reason")},
                "createdAt": assistant_message.created_at,
            })
            logger.info(
                "bedrock stream provider=%s operation=%s first_delta=%s delta_count=%s elapsed_ms=%s fallback_permitted=%s completion_status=%s",
                "bedrock", "converse_stream", first_delta_sent, len(collected_answer),
                final_response.get("provider_metadata", {}).get("latency_ms"), False, "completed",
            )
        except Exception as exc:
            # print("STREAM ERROR:", repr(exc))
            logger.error(
                "bedrock stream provider=%s operation=%s failure_stage=%s exception_class=%s first_delta=%s completion_status=failed",
                "bedrock", "converse_stream", failure_stage, type(exc).__name__, first_delta_sent,
            )
            yield sse_event("error", {
                "code": "STREAM_FAILED",
                "message": str(exc),
                "fallbackPermitted": not first_delta_sent,
            })

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
