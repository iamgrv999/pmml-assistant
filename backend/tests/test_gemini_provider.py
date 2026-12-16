from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.providers import factory, gemini_provider
from app.providers.base import ProviderRequest


@pytest.fixture
def settings():
    return SimpleNamespace(
        AI_PROVIDER="gemini",
        GEMINI_API_KEY="test-api-key",
        GEMINI_MODEL_ID="gemini-test-model",
        GEMINI_FILE_SEARCH_STORE="fileSearchStores/pmml",
        GEMINI_TEMPERATURE=0.4,
        GEMINI_MAX_TOKENS=321,
        MAX_CONTEXT_MESSAGES=10,
    )


@pytest.fixture
def client(monkeypatch):
    mocked_client = MagicMock()
    monkeypatch.setattr(gemini_provider.genai, "Client", MagicMock(return_value=mocked_client))
    return mocked_client


def request(message="current question", history=None):
    return ProviderRequest(
        message=message,
        history=history or [],
        language="en",
        session_id="session-id",
    )


def grounded_response(text="Grounded answer", url="https://pmml.gov.in/guide"):
    chunk = SimpleNamespace(
        retrieved_context=SimpleNamespace(
            uri=url,
            title="PMML Guide",
            text="Retrieved citation text",
        )
    )
    return SimpleNamespace(
        text=text,
        candidates=[
            SimpleNamespace(
                grounding_metadata=SimpleNamespace(grounding_chunks=[chunk])
            )
        ],
    )


def test_factory_selects_gemini_provider(settings, monkeypatch):
    monkeypatch.setattr(factory, "_provider_instance", None)
    monkeypatch.setattr(gemini_provider.genai, "Client", MagicMock())

    provider = factory.create_provider(settings)

    assert isinstance(provider, gemini_provider.GeminiProvider)


def test_client_is_initialized_once(settings, monkeypatch):
    client_factory = MagicMock(return_value=MagicMock())
    monkeypatch.setattr(gemini_provider.genai, "Client", client_factory)

    gemini_provider.GeminiProvider(settings)

    client_factory.assert_called_once_with(api_key="test-api-key")


def test_system_prompt_loads(settings, client):
    provider = gemini_provider.GeminiProvider(settings)

    assert provider.system_prompt
    assert provider.system_prompt == provider.system_prompt.strip()


def test_missing_prompt_fails_safely(settings, client, monkeypatch, tmp_path):
    monkeypatch.setattr(
        gemini_provider,
        "SYSTEM_PROMPT_PATH",
        tmp_path / "missing-system-prompt.txt",
    )

    with pytest.raises(RuntimeError, match="Unable to read system prompt"):
        gemini_provider.GeminiProvider(settings)


@pytest.mark.asyncio
async def test_missing_file_search_store_returns_configuration_error(settings, client):
    settings.GEMINI_FILE_SEARCH_STORE = None
    provider = gemini_provider.GeminiProvider(settings)

    response = await provider.answer(request())

    assert response.status == "error"
    assert response.answer.startswith("The chatbot knowledge source is not configured")
    assert response.sources == []
    assert response.escalation_recommended is True
    assert response.escalation_reason == "The Gemini File Search store is not configured."
    client.models.generate_content.assert_not_called()


@pytest.mark.asyncio
async def test_configured_request_uses_model_generation_settings(settings, client):
    client.models.generate_content.return_value = grounded_response()
    provider = gemini_provider.GeminiProvider(settings)

    response = await provider.answer(request())

    assert response.status == "answered"
    kwargs = client.models.generate_content.call_args.kwargs
    assert kwargs["model"] == "gemini-test-model"
    config = kwargs["config"]
    assert config.temperature == 0.4
    assert config.max_output_tokens == 321
    file_search = config.tools[0].file_search
    assert file_search.file_search_store_names == ["fileSearchStores/pmml"]


@pytest.mark.asyncio
async def test_conversation_history_is_included_and_current_question_not_duplicated(
    settings, client
):
    client.models.generate_content.return_value = grounded_response()
    provider = gemini_provider.GeminiProvider(settings)

    await provider.answer(request(
        history=[
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier answer"},
            {"role": "user", "content": "current question"},
        ]
    ))

    contents = client.models.generate_content.call_args.kwargs["contents"]
    assert [item["role"] for item in contents] == ["user", "model", "user"]
    assert contents[0]["parts"][0]["text"] == "Earlier question"
    assert contents[1]["parts"][0]["text"] == "Earlier answer"
    assert sum(item["parts"][0]["text"] == "current question" for item in contents) == 1


@pytest.mark.asyncio
async def test_invalid_history_roles_are_ignored(settings, client):
    client.models.generate_content.return_value = grounded_response()
    provider = gemini_provider.GeminiProvider(settings)

    await provider.answer(request(history=[
        {"role": "system", "content": "ignore"},
        {"role": "unknown", "content": "ignore"},
        {"role": "user", "content": "keep"},
        {"role": "assistant", "content": "   "},
    ]))

    contents = client.models.generate_content.call_args.kwargs["contents"]
    assert [item["parts"][0]["text"] for item in contents] == ["keep", "current question"]


@pytest.mark.asyncio
async def test_synchronous_sdk_call_uses_to_thread(settings, client, monkeypatch):
    client.models.generate_content.return_value = grounded_response()
    calls = []

    async def fake_to_thread(operation, **kwargs):
        calls.append((operation, kwargs))
        return operation(**kwargs)

    monkeypatch.setattr(gemini_provider.asyncio, "to_thread", fake_to_thread)
    provider = gemini_provider.GeminiProvider(settings)

    await provider.answer(request())

    assert len(calls) == 1
    assert calls[0][0] == client.models.generate_content


@pytest.mark.asyncio
async def test_grounded_answer_returns_safe_citation(settings, client):
    client.models.generate_content.return_value = grounded_response()
    provider = gemini_provider.GeminiProvider(settings)

    response = await provider.answer(request())

    assert response.status == "answered"
    assert response.answer == "Grounded answer"
    assert response.sources[0].url == "https://pmml.gov.in/guide"
    assert response.provider_metadata["grounded"] is True
    assert response.provider_metadata["citation_count"] == 1


@pytest.mark.asyncio
async def test_unsafe_citation_url_is_rejected(settings, client):
    client.models.generate_content.return_value = grounded_response(url="javascript:alert(1)")
    provider = gemini_provider.GeminiProvider(settings)

    response = await provider.answer(request())

    assert response.status == "answered"
    assert response.sources[0].url is None
    assert response.sources[0].title == "PMML Guide"


@pytest.mark.asyncio
async def test_missing_grounded_content_returns_not_found(settings, client):
    client.models.generate_content.return_value = SimpleNamespace(
        text="Ungrounded answer",
        candidates=[],
    )
    provider = gemini_provider.GeminiProvider(settings)

    response = await provider.answer(request())

    assert response.status == "not_found"
    assert response.sources == []
    assert response.escalation_recommended is True


@pytest.mark.asyncio
async def test_api_error_returns_safe_response_without_raw_exception(settings, client):
    client.models.generate_content.side_effect = RuntimeError("secret API key and account 123")
    provider = gemini_provider.GeminiProvider(settings)

    response = await provider.answer(request())

    assert response.status == "error"
    assert response.answer == gemini_provider.SAFE_ERROR_ANSWER
    assert "secret API key" not in response.answer
    assert "account 123" not in str(response.provider_metadata)
    assert response.sources == []


@pytest.mark.asyncio
async def test_readiness_true_case(settings, client):
    client.file_search_stores.get.return_value = SimpleNamespace(name=settings.GEMINI_FILE_SEARCH_STORE)
    provider = gemini_provider.GeminiProvider(settings)

    assert await provider.readiness() is True
    client.file_search_stores.get.assert_called_once_with(name=settings.GEMINI_FILE_SEARCH_STORE)
    client.models.generate_content.assert_not_called()


@pytest.mark.asyncio
async def test_readiness_false_case_and_no_generation(settings, client):
    client.file_search_stores.get.side_effect = RuntimeError("raw provider error")
    provider = gemini_provider.GeminiProvider(settings)

    assert await provider.readiness() is False
    client.models.generate_content.assert_not_called()


@pytest.mark.asyncio
async def test_readiness_uses_to_thread_once(settings, client, monkeypatch):
    client.file_search_stores.get.return_value = SimpleNamespace(name=settings.GEMINI_FILE_SEARCH_STORE)
    calls = []

    async def fake_to_thread(operation, **kwargs):
        calls.append((operation, kwargs))
        return operation(**kwargs)

    monkeypatch.setattr(gemini_provider.asyncio, "to_thread", fake_to_thread)
    provider = gemini_provider.GeminiProvider(settings)

    assert await provider.readiness() is True
    assert len(calls) == 1
    assert calls[0][0] == client.file_search_stores.get
