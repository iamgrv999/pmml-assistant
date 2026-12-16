import json

import pytest
from httpx import AsyncClient

from app.dependencies import get_ai_provider
from app.main import app
from app.providers.base import ProviderResponse
from app.providers.bedrock_provider import STREAM_SENTINEL
from app.providers.base import Source


class StreamingProvider:
    async def stream_answer(self, request, event_queue):
        for text in ("PMML ", "is located ", "in New Delhi."):
            event_queue.put({"type": "delta", "text": text})
        event_queue.put({
            "type": "complete",
            "response": ProviderResponse(
                answer="PMML is located in New Delhi.",
                status="answered",
                sources=[Source(title="PMML Guide", url="https://pmml.gov.in/guide")],
                provider_metadata={"provider": "bedrock", "latency_ms": 1},
            ),
        })
        event_queue.put(STREAM_SENTINEL)
        return None


@pytest.mark.asyncio
async def test_stream_route_forwards_deltas_before_complete(client: AsyncClient):
    app.dependency_overrides[get_ai_provider] = lambda: StreamingProvider()
    try:
        session_response = await client.post("/api/v1/sessions", json={})
        session_id = session_response.json()["sessionId"]

        response = await client.post(
            "/api/v1/chat/stream",
            json={"sessionId": session_id, "message": "Where is PMML located?"},
        )

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        blocks = [block for block in response.text.split("\n\n") if block.strip()]
        events = []
        for block in blocks:
            lines = block.splitlines()
            event_name = next(line[7:] for line in lines if line.startswith("event: "))
            payload = json.loads(next(line[6:] for line in lines if line.startswith("data: ")))
            events.append((event_name, payload))

        assert [name for name, _ in events] == ["start", "delta", "delta", "delta", "complete"]
        assert [payload["text"] for name, payload in events if name == "delta"] == [
            "PMML ", "is located ", "in New Delhi."
        ]
    finally:
        app.dependency_overrides.pop(get_ai_provider, None)