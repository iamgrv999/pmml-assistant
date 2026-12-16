import pytest
from httpx import AsyncClient

@pytest.mark.asyncio
async def test_create_session(client: AsyncClient):
    resp = await client.post("/api/v1/sessions", json={"visitorId": "test", "language": "en"})
    assert resp.status_code == 201
    assert "sessionId" in resp.json()

@pytest.mark.asyncio
async def test_get_session(client: AsyncClient):
    resp = await client.post("/api/v1/sessions", json={"visitorId": "test"})
    session_id = resp.json()["sessionId"]
    
    resp2 = await client.get(f"/api/v1/sessions/{session_id}")
    assert resp2.status_code == 200
    assert resp2.json()["sessionId"] == session_id

@pytest.mark.asyncio
async def test_delete_session(client: AsyncClient):
    resp = await client.post("/api/v1/sessions", json={"visitorId": "test"})
    session_id = resp.json()["sessionId"]
    
    resp2 = await client.delete(f"/api/v1/sessions/{session_id}")
    assert resp2.status_code == 200
    
    resp3 = await client.get(f"/api/v1/sessions/{session_id}")
    assert resp3.status_code == 404
