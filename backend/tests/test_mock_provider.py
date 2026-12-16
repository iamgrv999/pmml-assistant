import pytest
import asyncio
from app.providers.mock_provider import MockProvider
from app.providers.base import ProviderRequest
from app.config import Settings

@pytest.mark.asyncio
async def test_mock_provider():
    provider = MockProvider(Settings())
    req = ProviderRequest(message="museum tickets", history=[], language="en", session_id="123")
    resp = await provider.answer(req)
    assert resp.status == "answered"
    assert "museum" in resp.answer.lower()
    
    req_unknown = ProviderRequest(message="random things", history=[], language="en", session_id="123")
    resp2 = await provider.answer(req_unknown)
    assert resp2.status == "not_found"
    assert resp2.escalation_recommended is True


@pytest.mark.asyncio
async def test_mock_provider_does_not_reuse_museum_topic_for_unrelated_message():
    provider = MockProvider(Settings())
    history = [
        {"role": "user", "content": "tell me about the museum"},
        {"role": "assistant", "content": "This is mock info about museum."},
    ]
    request = ProviderRequest(message="wef", history=history, language="en", session_id="123")

    response = await provider.answer(request)

    assert response.status == "not_found"
    assert response.escalation_recommended is True
    assert response.sources == []


@pytest.mark.asyncio
async def test_mock_provider_reuses_museum_topic_for_genuine_follow_up():
    provider = MockProvider(Settings())
    history = [
        {"role": "user", "content": "tell me about the museum"},
        {"role": "assistant", "content": "This is mock info about museum."},
    ]
    request = ProviderRequest(message="tell me more", history=history, language="en", session_id="123")

    response = await provider.answer(request)

    assert response.status == "answered"
    assert any(source.title == "Museum Info" for source in response.sources)
