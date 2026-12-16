import pytest
from httpx import AsyncClient

@pytest.mark.asyncio
async def test_escalation_valid(client: AsyncClient):
    sess = await client.post("/api/v1/sessions", json={})
    session_id = sess.json()["sessionId"]
    
    resp = await client.post("/api/v1/escalations", json={
        "sessionId": session_id,
        "subject": "Need help",
        "category": "Other",
        "description": "Please help me with this.",
        "contactEmail": "test@example.com",
        "privacyConsent": True
    })
    assert resp.status_code == 201
    assert "escalationId" in resp.json()

@pytest.mark.asyncio
async def test_escalation_no_contact(client: AsyncClient):
    sess = await client.post("/api/v1/sessions", json={})
    session_id = sess.json()["sessionId"]
    
    resp = await client.post("/api/v1/escalations", json={
        "sessionId": session_id,
        "subject": "Need help",
        "category": "Other",
        "description": "Please help me with this.",
        "privacyConsent": True
    })
    assert resp.status_code == 422
