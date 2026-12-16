from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import queue

import pytest
from botocore.exceptions import (
    ClientError,
    EndpointConnectionError,
    ReadTimeoutError,
)

from app.providers import bedrock_provider
from app.providers.base import ProviderRequest


@pytest.fixture
def settings():
    return SimpleNamespace(
        AWS_REGION="us-east-1",
        AWS_ACCESS_KEY_ID="test-key-id",
        AWS_SECRET_ACCESS_KEY="test-secret-key",
        BEDROCK_KNOWLEDGE_BASE_ID="knowledge-base-id",
        BEDROCK_MODEL_ID="model-id",
        BEDROCK_INFERENCE_PROFILE_ARN=None,
        BEDROCK_GUARDRAIL_ID=None,
        BEDROCK_GUARDRAIL_VERSION=None,
        BEDROCK_NUMBER_OF_RESULTS=5,
        BEDROCK_RELEVANCE_THRESHOLD=0.3,
        BEDROCK_TEMPERATURE=0.1,
        BEDROCK_MAX_TOKENS=700,
        BEDROCK_MAX_RETRIES=2,
        MAX_CONTEXT_MESSAGES=10,
    )


@pytest.fixture
def mocked_boto3(monkeypatch):
    knowledge_base_client = MagicMock()
    model_client = MagicMock()
    client_factory = MagicMock(side_effect=[knowledge_base_client, model_client])
    monkeypatch.setattr(bedrock_provider.boto3, "client", client_factory)
    return knowledge_base_client, model_client


def test_bedrock_provider_loads_non_empty_system_prompt(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)

    assert provider.system_prompt
    assert provider.system_prompt == provider.system_prompt.strip()


def test_bedrock_provider_loads_system_prompt_file(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)
    expected = bedrock_provider.SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()

    assert provider.system_prompt == expected


@pytest.mark.asyncio
async def test_converse_uses_loaded_system_prompt(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.return_value = {
        "retrievalResults": [
            {
                "score": 0.9,
                "location": {"webLocation": {"url": "https://pmml.gov.in"}},
                "content": {"text": "Museum information."},
            }
        ]
    }
    model_client.converse.return_value = {
        "output": {"message": {"content": [{"text": "Answer"}]}}
    }
    provider = bedrock_provider.BedrockProvider(settings)

    await provider.answer(
        ProviderRequest(message="museum", history=[], language="en", session_id="session-id")
    )

    converse_kwargs = model_client.converse.call_args.kwargs
    assert converse_kwargs["system"] == [{"text": provider.system_prompt}]


@pytest.mark.asyncio
async def test_stream_answer_forwards_each_content_delta(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.return_value = {
        "retrievalResults": [retrieval_result(0.9, "Approved context.")]
    }
    model_client.converse_stream.return_value = {
        "stream": [
            {"messageStart": {"role": "assistant"}},
            {"contentBlockStart": {"start": {}}},
            {"contentBlockDelta": {"delta": {"text": "PMML "}}},
            {"contentBlockDelta": {"delta": {"text": "is located "}}},
            {"contentBlockDelta": {"delta": {"text": "in New Delhi."}}},
            {"contentBlockStop": {}},
            {"messageStop": {"stopReason": "end_turn"}},
            {"metadata": {"usage": {"outputTokens": 3}}},
        ]
    }
    provider = bedrock_provider.BedrockProvider(settings)
    events = queue.Queue()

    result = await provider.stream_answer(make_request(), events)

    assert result is None
    received = []
    while True:
        event = events.get_nowait()
        if event is bedrock_provider.STREAM_SENTINEL:
            break
        received.append(event)

    assert [event["text"] for event in received if event["type"] == "delta"] == [
        "PMML ", "is located ", "in New Delhi."
    ]
    assert received[-1]["type"] == "complete"
    assert received[-1]["response"].answer == "PMML is located in New Delhi."
    request = model_client.converse_stream.call_args.kwargs
    assert request["modelId"] == "model-id"
    assert request["system"] == [{"text": provider.system_prompt}]


def test_missing_system_prompt_raises_runtime_error(settings, mocked_boto3, monkeypatch, tmp_path):
    missing_path = tmp_path / "missing-system-prompt.txt"
    monkeypatch.setattr(bedrock_provider, "SYSTEM_PROMPT_PATH", missing_path)

    with pytest.raises(RuntimeError, match="Unable to read system prompt"):
        bedrock_provider.BedrockProvider(settings)


def test_empty_system_prompt_raises_runtime_error(settings, mocked_boto3, monkeypatch, tmp_path):
    empty_path = tmp_path / "empty-system-prompt.txt"
    empty_path.write_text(" \n\t", encoding="utf-8")
    monkeypatch.setattr(bedrock_provider, "SYSTEM_PROMPT_PATH", empty_path)

    with pytest.raises(RuntimeError, match="System prompt is empty"):
        bedrock_provider.BedrockProvider(settings)


def make_request(message="current question", history=None):
    return ProviderRequest(
        message=message,
        history=history or [],
        language="en",
        session_id="session-id",
    )


def message_text(message):
    return message["content"][0]["text"]


def test_prior_user_and_assistant_turns_are_passed_to_converse(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.return_value = {
        "retrievalResults": [
            {
                "score": 0.9,
                "location": {},
                "content": {"text": "Approved context."},
            }
        ]
    }
    model_client.converse.return_value = {
        "output": {"message": {"content": [{"text": "Answer"}]}}
    }
    provider = bedrock_provider.BedrockProvider(settings)
    request = make_request(
        history=[
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier answer"},
        ]
    )

    import asyncio
    asyncio.run(provider.answer(request))

    messages = model_client.converse.call_args.kwargs["messages"]
    assert [message["role"] for message in messages] == ["user", "assistant", "user"]
    assert message_text(messages[0]) == "Earlier question"
    assert message_text(messages[1]) == "Earlier answer"


def test_current_user_question_is_not_duplicated(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)
    request = make_request(
        history=[
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier answer"},
            {"role": "user", "content": "current question"},
        ]
    )

    messages = provider._build_converse_messages(request, "Approved context.")

    assert len(messages) == 3
    assert sum(message_text(message).count("User Question: current question") for message in messages) == 1


def test_invalid_roles_are_ignored(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)
    request = make_request(
        history=[
            {"role": "system", "content": "Ignore system"},
            {"role": "system_event", "content": "Ignore event"},
            {"role": "unknown", "content": "Ignore unknown"},
            {"role": "user", "content": "Keep user"},
        ]
    )

    messages = provider._build_converse_messages(request, "Context")

    assert [message["role"] for message in messages] == ["user"]
    assert "Keep user" in message_text(messages[0])
    assert "Ignore" not in message_text(messages[0])


def test_empty_history_entries_are_ignored(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)
    request = make_request(
        history=[
            {"role": "user", "content": "   "},
            {"role": "assistant", "content": ""},
            {"role": "user", "content": 123},
        ]
    )

    messages = provider._build_converse_messages(request, "Context")

    assert len(messages) == 1
    assert messages[0]["role"] == "user"
    assert "Context" in message_text(messages[0])


def test_assistant_only_first_entry_is_discarded(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)
    request = make_request(
        history=[
            {"role": "assistant", "content": "Orphaned answer"},
            {"role": "user", "content": "Valid question"},
        ]
    )

    messages = provider._build_converse_messages(request, "Context")

    assert [message["role"] for message in messages] == ["user"]
    assert "Orphaned answer" not in message_text(messages[0])


def test_consecutive_same_role_entries_are_merged(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)
    request = make_request(
        history=[
            {"role": "user", "content": "First question"},
            {"role": "user", "content": "Second question"},
            {"role": "assistant", "content": "Answer"},
        ]
    )

    messages = provider._build_converse_messages(request, "Context")

    assert [message["role"] for message in messages] == ["user", "assistant", "user"]
    assert message_text(messages[0]) == "First question\nSecond question"


def test_history_order_is_preserved(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)
    request = make_request(
        history=[
            {"role": "user", "content": "First"},
            {"role": "assistant", "content": "Second"},
            {"role": "user", "content": "Third"},
        ]
    )

    messages = provider._build_converse_messages(request, "Context")

    assert [message_text(message) for message in messages] == [
        "First",
        "Second",
        "Third\n<context>\nContext\n</context>\n\nRespond in the same language as this user message.\nUser Question: current question",
    ]


def test_history_is_limited_to_max_context_messages(settings, mocked_boto3):
    settings.MAX_CONTEXT_MESSAGES = 2
    provider = bedrock_provider.BedrockProvider(settings)
    request = make_request(
        history=[
            {"role": "user", "content": "Old question"},
            {"role": "assistant", "content": "Old answer"},
            {"role": "user", "content": "Recent question"},
            {"role": "assistant", "content": "Recent answer"},
        ]
    )

    messages = provider._build_converse_messages(request, "Context")

    assert [message_text(message) for message in messages] == [
        "Recent question",
        "Recent answer",
        "<context>\nContext\n</context>\n\nRespond in the same language as this user message.\nUser Question: current question",
    ]


def test_retrieved_context_appears_only_in_final_user_turn(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)
    request = make_request(
        history=[
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier answer"},
        ]
    )

    messages = provider._build_converse_messages(request, "Approved context")

    assert "Approved context" not in message_text(messages[0])
    assert "Approved context" not in message_text(messages[1])
    assert "Approved context" in message_text(messages[-1])
    assert messages[-1]["role"] == "user"


def test_empty_history_produces_one_current_user_message(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)

    messages = provider._build_converse_messages(make_request(), "Context")

    assert len(messages) == 1
    assert messages[0]["role"] == "user"
    assert "User Question: current question" in message_text(messages[0])


def configure_successful_answer(knowledge_base_client, model_client, results):
    knowledge_base_client.retrieve.return_value = {"retrievalResults": results}
    model_client.converse.return_value = {
        "output": {"message": {"content": [{"text": "Answer"}]}}
    }


def retrieval_result(score, text):
    return {
        "score": score,
        "location": {},
        "content": {"text": text},
    }


@pytest.mark.asyncio
async def test_configured_number_of_results_is_passed_to_retrieve(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    settings.BEDROCK_NUMBER_OF_RESULTS = 12
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [retrieval_result(0.9, "Approved context")],
    )
    provider = bedrock_provider.BedrockProvider(settings)

    await provider.answer(make_request())

    retrieve_kwargs = knowledge_base_client.retrieve.call_args.kwargs
    assert retrieve_kwargs["retrievalConfiguration"]["vectorSearchConfiguration"][
        "numberOfResults"
    ] == 12


@pytest.mark.asyncio
async def test_configured_relevance_threshold_controls_retained_results(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    settings.BEDROCK_RELEVANCE_THRESHOLD = 0.5
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [
            retrieval_result(0.49, "Below threshold"),
            retrieval_result(0.5, "Equal to threshold"),
        ],
    )
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert len(response.sources) == 1
    assert "Equal to threshold" in message_text(
        model_client.converse.call_args.kwargs["messages"][-1]
    )
    assert "Below threshold" not in message_text(
        model_client.converse.call_args.kwargs["messages"][-1]
    )


@pytest.mark.asyncio
async def test_temperature_and_max_tokens_are_passed_to_converse(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    settings.BEDROCK_TEMPERATURE = 0.7
    settings.BEDROCK_MAX_TOKENS = 900
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [retrieval_result(0.9, "Approved context")],
    )
    provider = bedrock_provider.BedrockProvider(settings)

    await provider.answer(make_request())

    assert model_client.converse.call_args.kwargs["inferenceConfig"] == {
        "temperature": 0.7,
        "maxTokens": 900,
    }


@pytest.mark.asyncio
async def test_model_id_is_used_without_inference_profile(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [retrieval_result(0.9, "Approved context")],
    )
    provider = bedrock_provider.BedrockProvider(settings)

    await provider.answer(make_request())

    assert model_client.converse.call_args.kwargs["modelId"] == "model-id"


@pytest.mark.asyncio
async def test_inference_profile_is_used_when_configured(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    settings.BEDROCK_INFERENCE_PROFILE_ARN = "arn:aws:bedrock:us-east-1:123:profile/test"
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [retrieval_result(0.9, "Approved context")],
    )
    provider = bedrock_provider.BedrockProvider(settings)

    await provider.answer(make_request())

    assert model_client.converse.call_args.kwargs["modelId"] == settings.BEDROCK_INFERENCE_PROFILE_ARN


@pytest.mark.asyncio
async def test_inference_profile_takes_precedence_over_model_id(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    settings.BEDROCK_INFERENCE_PROFILE_ARN = "arn:aws:bedrock:us-east-1:123:profile/priority"
    settings.BEDROCK_MODEL_ID = "model-id-that-must-not-win"
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [retrieval_result(0.9, "Approved context")],
    )
    provider = bedrock_provider.BedrockProvider(settings)

    await provider.answer(make_request())

    assert model_client.converse.call_args.kwargs["modelId"] == settings.BEDROCK_INFERENCE_PROFILE_ARN


@pytest.mark.asyncio
async def test_guardrail_config_is_omitted_when_not_configured(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [retrieval_result(0.9, "Approved context")],
    )
    provider = bedrock_provider.BedrockProvider(settings)

    await provider.answer(make_request())

    assert "guardrailConfig" not in model_client.converse.call_args.kwargs


@pytest.mark.asyncio
async def test_guardrail_config_is_sent_with_trace_enabled(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    settings.BEDROCK_GUARDRAIL_ID = "guardrail-id"
    settings.BEDROCK_GUARDRAIL_VERSION = "DRAFT"
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [retrieval_result(0.9, "Approved context")],
    )
    provider = bedrock_provider.BedrockProvider(settings)

    await provider.answer(make_request())

    assert model_client.converse.call_args.kwargs["guardrailConfig"] == {
        "guardrailIdentifier": "guardrail-id",
        "guardrailVersion": "DRAFT",
        "trace": "enabled",
    }


@pytest.mark.asyncio
async def test_guardrail_intervention_returns_safe_blocked_response(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [retrieval_result(0.9, "Approved context")],
    )
    model_client.converse.return_value = {
        "stopReason": "guardrail_intervened",
        "output": {"message": {"content": [{"text": "Raw blocked model text"}]}},
        "trace": {"guardrail": {"internalPolicy": "do not expose"}},
    }
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert response.status == "blocked"
    assert response.answer == (
        "I’m unable to help with that request. You may submit a support enquiry "
        "if you need further assistance."
    )
    assert response.sources == []
    assert response.escalation_recommended is True
    assert response.escalation_reason == (
        "The request was blocked by the configured safety controls."
    )
    assert response.provider_metadata == {
        "provider": "bedrock",
        "guardrail_intervened": True,
    }
    assert "Raw blocked model text" not in response.answer
    assert "internalPolicy" not in response.answer


@pytest.mark.asyncio
async def test_guardrail_trace_blocking_action_returns_safe_blocked_response(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [retrieval_result(0.9, "Approved context")],
    )
    model_client.converse.return_value = {
        "stopReason": "end_turn",
        "output": {"message": {"content": [{"text": "Raw blocked model text"}]}},
        "trace": {"guardrail": {"outputAssessments": [{"action": "BLOCKED"}]}},
    }
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert response.status == "blocked"
    assert response.sources == []
    assert response.escalation_recommended is True
    assert "Raw blocked model text" not in response.answer


@pytest.mark.asyncio
async def test_normal_response_remains_unchanged_without_intervention(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [retrieval_result(0.9, "Approved context")],
    )
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert response.status == "answered"
    assert response.answer == "Answer"
    assert response.escalation_recommended is False
    assert response.provider_metadata["provider"] == "bedrock"


def test_valid_result_uses_title_and_source_url_metadata(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)

    parsed = provider._parse_retrieval_result({
        "score": 0.9,
        "metadata": {
            "title": "Museum Guide",
            "source_url": "https://pmml.gov.in/guide",
            "document_key": "doc-1",
            "source_type": "pdf",
        },
        "content": {"text": "Museum information."},
    })

    text, source = parsed
    assert text == "Museum information."
    assert source.title == "Museum Guide"
    assert source.url == "https://pmml.gov.in/guide"
    assert source.documentKey == "doc-1"
    assert source.sourceType == "pdf"


def test_s3_result_without_public_metadata_has_no_url(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)

    parsed = provider._parse_retrieval_result({
        "score": 0.9,
        "location": {"s3Location": {"uri": "s3://private-bucket/docs/museum-guide.pdf"}},
        "content": {"text": "Museum information."},
    })

    _, source = parsed
    assert source.url is None
    assert source.title == "Official PMML source"


def test_s3_uri_is_never_exposed_as_public_url(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)

    _, source = provider._parse_retrieval_result({
        "score": 0.9,
        "location": {"s3Location": {"uri": "s3://private-bucket/docs/museum-guide.pdf"}},
        "content": {"text": "Museum information."},
    })

    assert source.url is None


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "javascript:alert(1)",
        "data:text/plain,unsafe",
        "file:///C:/private/document.pdf",
        "C:\\private\\document.pdf",
    ],
)
def test_unsafe_source_urls_are_rejected(settings, mocked_boto3, unsafe_url):
    provider = bedrock_provider.BedrockProvider(settings)

    _, source = provider._parse_retrieval_result({
        "score": 0.9,
        "metadata": {"source_url": unsafe_url},
        "content": {"text": "Museum information."},
    })

    assert source.url is None


@pytest.mark.parametrize(
    "result",
    [
        "not a result",
        {"score": 0.9, "content": []},
        {"score": "0.9", "content": {"text": "Text"}},
        {"score": 0.9, "content": {"text": 123}},
    ],
)
def test_invalid_content_structure_is_ignored(settings, mocked_boto3, result):
    provider = bedrock_provider.BedrockProvider(settings)

    assert provider._parse_retrieval_result(result) is None


def test_empty_retrieved_text_is_ignored(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)

    assert provider._parse_retrieval_result({
        "score": 0.9,
        "content": {"text": " \n\t"},
    }) is None


def test_result_below_threshold_is_ignored(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)

    assert provider._parse_retrieval_result({
        "score": 0.29,
        "content": {"text": "Below threshold"},
    }) is None


def test_result_equal_to_threshold_is_retained(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)

    parsed = provider._parse_retrieval_result({
        "score": settings.BEDROCK_RELEVANCE_THRESHOLD,
        "content": {"text": "Equal threshold"},
    })

    assert parsed[0] == "Equal threshold"


def test_metadata_title_takes_priority_over_s3_filename(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)

    _, source = provider._parse_retrieval_result({
        "score": 0.9,
        "metadata": {"title": "Museum Collection"},
        "location": {"s3Location": {"uri": "s3://bucket/internal/file-name.pdf"}},
        "content": {"text": "Museum information."},
    })

    assert source.title == "Museum Collection"


def test_s3_filename_is_not_used_as_fallback_title(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)

    _, source = provider._parse_retrieval_result({
        "score": 0.9,
        "location": {"s3Location": {"uri": "s3://bucket/internal/file-name.pdf"}},
        "content": {"text": "Museum information."},
    })

    assert source.title == "Official PMML source"


def test_excerpt_is_normalized_and_limited_to_300_characters(settings, mocked_boto3):
    provider = bedrock_provider.BedrockProvider(settings)
    text = "  one\n\ttwo  " + (" x" * 200)

    _, source = provider._parse_retrieval_result({
        "score": 0.9,
        "content": {"text": text},
    })

    assert source.excerpt == source.excerpt.strip()
    assert "\n" not in source.excerpt
    assert "\t" not in source.excerpt
    assert len(source.excerpt) <= 300


@pytest.mark.asyncio
async def test_duplicate_sources_are_removed(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [
            {
                "score": 0.9,
                "metadata": {"source_url": "https://pmml.gov.in/museum"},
                "content": {"text": "First text."},
            },
            {
                "score": 0.8,
                "metadata": {"source_url": "https://pmml.gov.in/museum"},
                "content": {"text": "Second text."},
            },
        ],
    )
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert len(response.sources) == 1


@pytest.mark.asyncio
async def test_malformed_results_do_not_crash_provider(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.return_value = {
        "retrievalResults": [
            None,
            {"content": []},
            {"score": "bad", "content": {"text": "Text"}},
            {"score": 0.9, "content": {"text": None}},
        ]
    }
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert response.status == "not_found"
    assert response.sources == []
    model_client.converse.assert_not_called()


@pytest.mark.asyncio
async def test_no_usable_results_return_not_found_and_escalation(settings, mocked_boto3):
    knowledge_base_client, _ = mocked_boto3
    knowledge_base_client.retrieve.return_value = {
        "retrievalResults": [retrieval_result(0.1, "Too weak")]
    }
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert response.status == "not_found"
    assert response.answer == (
        "I couldn't find information regarding your query. "
        "You may contact PMML Support for further assistance."
    )
    assert response.sources == []
    assert response.escalation_recommended is True
    assert response.escalation_reason == "No relevant approved content was found."


@pytest.mark.asyncio
async def test_text_without_public_url_is_included_in_generation_context(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [
            {
                "score": 0.9,
                "location": {"s3Location": {"uri": "s3://bucket/private.pdf"}},
                "content": {"text": "Private approved context."},
            }
        ],
    )
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert response.status == "answered"
    assert response.sources[0].url is None
    final_message = model_client.converse.call_args.kwargs["messages"][-1]
    assert "Private approved context." in message_text(final_message)


def aws_error(code, message="sensitive AWS error details"):
    return ClientError(
        {"Error": {"Code": code, "Message": message}},
        "BedrockOperation",
    )


@pytest.mark.asyncio
async def test_retrieval_throttling_succeeds_after_one_retry(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.side_effect = [
        aws_error("ThrottlingException"),
        {"retrievalResults": [retrieval_result(0.9, "Approved context")]},
    ]
    model_client.converse.return_value = {
        "output": {"message": {"content": [{"text": "Answer"}]}}
    }
    provider = bedrock_provider.BedrockProvider(settings)
    provider._sleep = AsyncMock()

    response = await provider.answer(make_request())

    assert response.status == "answered"
    assert knowledge_base_client.retrieve.call_count == 2
    provider._sleep.assert_awaited_once_with(0.25)


@pytest.mark.asyncio
async def test_converse_throttling_succeeds_after_one_retry(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.return_value = {
        "retrievalResults": [retrieval_result(0.9, "Approved context")]
    }
    model_client.converse.side_effect = [
        aws_error("TooManyRequestsException"),
        {"output": {"message": {"content": [{"text": "Answer"}]}}},
    ]
    provider = bedrock_provider.BedrockProvider(settings)
    provider._sleep = AsyncMock()

    response = await provider.answer(make_request())

    assert response.status == "answered"
    assert model_client.converse.call_count == 2
    provider._sleep.assert_awaited_once_with(0.25)


@pytest.mark.asyncio
async def test_retry_stops_after_configured_maximum(settings, mocked_boto3):
    knowledge_base_client, _ = mocked_boto3
    settings.BEDROCK_MAX_RETRIES = 1
    knowledge_base_client.retrieve.side_effect = [
        aws_error("ServiceUnavailableException"),
        aws_error("ServiceUnavailableException"),
    ]
    provider = bedrock_provider.BedrockProvider(settings)
    provider._sleep = AsyncMock()

    response = await provider.answer(make_request())

    assert response.status == "error"
    assert knowledge_base_client.retrieve.call_count == 2
    assert response.provider_metadata["attempts"] == 2
    provider._sleep.assert_awaited_once_with(0.25)


@pytest.mark.asyncio
async def test_zero_max_retries_makes_no_retry(settings, mocked_boto3):
    knowledge_base_client, _ = mocked_boto3
    settings.BEDROCK_MAX_RETRIES = 0
    knowledge_base_client.retrieve.side_effect = [aws_error("ThrottlingException")]
    provider = bedrock_provider.BedrockProvider(settings)
    provider._sleep = AsyncMock()

    response = await provider.answer(make_request())

    assert response.status == "error"
    assert knowledge_base_client.retrieve.call_count == 1
    provider._sleep.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("error_code", ["AccessDeniedException", "UnauthorizedException"])
async def test_access_denied_is_not_retried(settings, mocked_boto3, error_code):
    knowledge_base_client, _ = mocked_boto3
    knowledge_base_client.retrieve.side_effect = [aws_error(error_code)]
    provider = bedrock_provider.BedrockProvider(settings)
    provider._sleep = AsyncMock()

    response = await provider.answer(make_request())

    assert response.status == "error"
    assert knowledge_base_client.retrieve.call_count == 1
    assert response.provider_metadata["operation"] == "retrieve"
    assert response.provider_metadata["error_category"] == "access_denied"
    assert response.provider_metadata["retryable"] is False
    provider._sleep.assert_not_awaited()


@pytest.mark.asyncio
async def test_validation_error_is_not_retried(settings, mocked_boto3):
    knowledge_base_client, _ = mocked_boto3
    knowledge_base_client.retrieve.side_effect = [aws_error("ValidationException")]
    provider = bedrock_provider.BedrockProvider(settings)
    provider._sleep = AsyncMock()

    response = await provider.answer(make_request())

    assert response.status == "error"
    assert knowledge_base_client.retrieve.call_count == 1
    assert response.provider_metadata["retryable"] is False
    provider._sleep.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "transport_error",
    [
        lambda: ReadTimeoutError(endpoint_url="https://bedrock.test"),
        lambda: EndpointConnectionError(endpoint_url="https://bedrock.test"),
    ],
)
async def test_transport_errors_are_retried(settings, mocked_boto3, transport_error):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.side_effect = [
        transport_error(),
        {"retrievalResults": [retrieval_result(0.9, "Approved context")]},
    ]
    model_client.converse.return_value = {
        "output": {"message": {"content": [{"text": "Answer"}]}}
    }
    provider = bedrock_provider.BedrockProvider(settings)
    provider._sleep = AsyncMock()

    response = await provider.answer(make_request())

    assert response.status == "answered"
    assert knowledge_base_client.retrieve.call_count == 2
    provider._sleep.assert_awaited_once_with(0.25)


@pytest.mark.asyncio
async def test_retrieval_failure_recommends_escalation(settings, mocked_boto3):
    knowledge_base_client, _ = mocked_boto3
    settings.BEDROCK_MAX_RETRIES = 0
    knowledge_base_client.retrieve.side_effect = [aws_error("InternalServerException")]
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert response.status == "error"
    assert response.escalation_recommended is True
    assert response.escalation_reason == (
        "The knowledge retrieval service is currently unavailable."
    )
    assert response.sources == []


@pytest.mark.asyncio
async def test_generation_failure_recommends_escalation(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    settings.BEDROCK_MAX_RETRIES = 0
    knowledge_base_client.retrieve.return_value = {
        "retrievalResults": [retrieval_result(0.9, "Approved context")]
    }
    model_client.converse.side_effect = [aws_error("ModelTimeoutException")]
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert response.status == "error"
    assert response.escalation_recommended is True
    assert response.escalation_reason == (
        "The response generation service is currently unavailable."
    )
    assert response.sources == []
    assert response.provider_metadata["operation"] == "converse"


@pytest.mark.asyncio
async def test_malformed_converse_response_is_not_retried(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.return_value = {
        "retrievalResults": [retrieval_result(0.9, "Approved context")]
    }
    model_client.converse.return_value = {"output": {"message": {"content": []}}}
    provider = bedrock_provider.BedrockProvider(settings)
    provider._sleep = AsyncMock()

    response = await provider.answer(make_request())

    assert response.status == "error"
    assert response.provider_metadata["operation"] == "converse"
    assert response.provider_metadata["error_category"] == "malformed_response"
    assert response.provider_metadata["retryable"] is False
    assert model_client.converse.call_count == 1
    provider._sleep.assert_not_awaited()


@pytest.mark.asyncio
async def test_safe_error_response_does_not_expose_aws_details(settings, mocked_boto3):
    knowledge_base_client, _ = mocked_boto3
    raw_message = "secret role arn arn:aws:iam::123456789012:role/private request id"
    settings.BEDROCK_MAX_RETRIES = 0
    knowledge_base_client.retrieve.side_effect = [aws_error("AccessDeniedException", raw_message)]
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert response.status == "error"
    assert raw_message not in response.answer
    assert raw_message not in str(response.provider_metadata)
    assert "123456789012" not in response.answer


@pytest.mark.asyncio
async def test_retrieve_is_executed_through_to_thread(settings, mocked_boto3, monkeypatch):
    knowledge_base_client, _ = mocked_boto3
    settings.BEDROCK_MAX_RETRIES = 0
    knowledge_base_client.retrieve.side_effect = [aws_error("AccessDeniedException")]
    to_thread_calls = []

    async def fake_to_thread(operation):
        to_thread_calls.append(operation)
        return operation()

    monkeypatch.setattr(bedrock_provider.asyncio, "to_thread", fake_to_thread)
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert response.status == "error"
    assert len(to_thread_calls) == 1
    assert knowledge_base_client.retrieve.call_count == 1


@pytest.mark.asyncio
async def test_converse_is_executed_through_to_thread(settings, mocked_boto3, monkeypatch):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.return_value = {
        "retrievalResults": [retrieval_result(0.9, "Approved context")]
    }
    model_client.converse.return_value = {
        "output": {"message": {"content": [{"text": "Answer"}]}}
    }
    to_thread_calls = []

    async def fake_to_thread(operation):
        to_thread_calls.append(operation)
        return operation()

    monkeypatch.setattr(bedrock_provider.asyncio, "to_thread", fake_to_thread)
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert response.status == "answered"
    assert len(to_thread_calls) == 2
    assert model_client.converse.call_count == 1


@pytest.mark.asyncio
async def test_each_retry_attempt_is_offloaded(settings, mocked_boto3, monkeypatch):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.side_effect = [
        aws_error("ThrottlingException"),
        {"retrievalResults": [retrieval_result(0.9, "Approved context")]},
    ]
    model_client.converse.return_value = {
        "output": {"message": {"content": [{"text": "Answer"}]}}
    }
    to_thread_calls = []

    async def fake_to_thread(operation):
        to_thread_calls.append(operation)
        return operation()

    monkeypatch.setattr(bedrock_provider.asyncio, "to_thread", fake_to_thread)
    provider = bedrock_provider.BedrockProvider(settings)
    provider._sleep = AsyncMock()

    response = await provider.answer(make_request())

    assert response.status == "answered"
    assert len(to_thread_calls) == 3
    provider._sleep.assert_awaited_once_with(0.25)


@pytest.mark.asyncio
async def test_worker_exception_reaches_existing_classifier(settings, mocked_boto3, monkeypatch):
    knowledge_base_client, _ = mocked_boto3
    settings.BEDROCK_MAX_RETRIES = 2
    knowledge_base_client.retrieve.side_effect = [aws_error("AccessDeniedException")]
    to_thread_calls = []

    async def fake_to_thread(operation):
        to_thread_calls.append(operation)
        return operation()

    monkeypatch.setattr(bedrock_provider.asyncio, "to_thread", fake_to_thread)
    provider = bedrock_provider.BedrockProvider(settings)
    provider._sleep = AsyncMock()

    response = await provider.answer(make_request())

    assert response.provider_metadata["error_category"] == "access_denied"
    assert response.provider_metadata["retryable"] is False
    assert len(to_thread_calls) == 1
    provider._sleep.assert_not_awaited()


@pytest.mark.asyncio
async def test_readiness_uses_agent_runtime_retrieve(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.return_value = {"retrievalResults": []}
    provider = bedrock_provider.BedrockProvider(settings)

    assert await provider.readiness() is True

    knowledge_base_client.retrieve.assert_called_once()
    model_client.converse.assert_not_called()
    retrieve_kwargs = knowledge_base_client.retrieve.call_args.kwargs
    assert retrieve_kwargs["knowledgeBaseId"] == settings.BEDROCK_KNOWLEDGE_BASE_ID
    assert retrieve_kwargs["retrievalQuery"]["text"]
    assert retrieve_kwargs["retrievalConfiguration"]["vectorSearchConfiguration"][
        "numberOfResults"
    ] == 1


@pytest.mark.asyncio
async def test_readiness_runs_retrieve_through_to_thread(settings, mocked_boto3, monkeypatch):
    knowledge_base_client, _ = mocked_boto3
    knowledge_base_client.retrieve.return_value = {"retrievalResults": []}
    to_thread_calls = []

    async def fake_to_thread(operation, **kwargs):
        to_thread_calls.append((operation, kwargs))
        return operation(**kwargs)

    monkeypatch.setattr(bedrock_provider.asyncio, "to_thread", fake_to_thread)
    provider = bedrock_provider.BedrockProvider(settings)

    assert await provider.readiness() is True

    assert len(to_thread_calls) == 1
    assert to_thread_calls[0][0] == knowledge_base_client.retrieve


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "retrieve_response",
    [
        {"retrievalResults": []},
        {"retrievalResults": [{"content": {"text": "PMML"}}]},
    ],
)
async def test_readiness_succeeds_for_empty_or_valid_results(
    settings, mocked_boto3, retrieve_response
):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.return_value = retrieve_response
    provider = bedrock_provider.BedrockProvider(settings)

    assert await provider.readiness() is True
    model_client.converse.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("error_code", [
    "AccessDeniedException",
    "ResourceNotFoundException",
])
async def test_readiness_returns_false_for_aws_client_errors(settings, mocked_boto3, error_code):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.side_effect = [aws_error(error_code)]
    provider = bedrock_provider.BedrockProvider(settings)

    assert await provider.readiness() is False
    assert knowledge_base_client.retrieve.call_count == 1
    model_client.converse.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "transport_error",
    [
        ReadTimeoutError(endpoint_url="https://bedrock.test"),
        EndpointConnectionError(endpoint_url="https://bedrock.test"),
    ],
)
async def test_readiness_returns_false_for_transport_errors(
    settings, mocked_boto3, transport_error
):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.side_effect = [transport_error]
    provider = bedrock_provider.BedrockProvider(settings)

    assert await provider.readiness() is False
    assert knowledge_base_client.retrieve.call_count == 1
    model_client.converse.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("malformed_response", [None, [], "invalid", 123])
async def test_readiness_returns_false_for_malformed_response(
    settings, mocked_boto3, malformed_response
):
    knowledge_base_client, model_client = mocked_boto3
    knowledge_base_client.retrieve.return_value = malformed_response
    provider = bedrock_provider.BedrockProvider(settings)

    assert await provider.readiness() is False
    assert knowledge_base_client.retrieve.call_count == 1
    model_client.converse.assert_not_called()


@pytest.mark.asyncio
async def test_readiness_does_not_retry(settings, mocked_boto3, monkeypatch):
    knowledge_base_client, _ = mocked_boto3
    knowledge_base_client.retrieve.side_effect = [aws_error("ThrottlingException")]
    to_thread_calls = []

    async def fake_to_thread(operation, **kwargs):
        to_thread_calls.append(operation)
        return operation(**kwargs)

    monkeypatch.setattr(bedrock_provider.asyncio, "to_thread", fake_to_thread)
    provider = bedrock_provider.BedrockProvider(settings)
    provider._sleep = AsyncMock()

    assert await provider.readiness() is False
    assert len(to_thread_calls) == 1
    provider._sleep.assert_not_awaited()


@pytest.mark.asyncio
async def test_normalized_citation_object_and_url_deduplication(settings, mocked_boto3):
    knowledge_base_client, model_client = mocked_boto3
    configure_successful_answer(
        knowledge_base_client,
        model_client,
        [
            {
                "score": 0.95,
                "metadata": {
                    "title": "PMML Visitor Information",
                    "source_url": "https://pmml.gov.in/visitor-info",
                    "document_key": "pmml-doc-001",
                    "source_type": "webpage",
                },
                "content": {"text": "Visitor details first block."},
            },
            {
                "score": 0.90,
                "metadata": {
                    "title": "Duplicate Link Page",
                    "source_url": "https://pmml.gov.in/visitor-info",
                    "document_key": "pmml-doc-002",
                    "source_type": "webpage",
                },
                "content": {"text": "Visitor details second block."},
            },
            {
                "score": 0.85,
                "metadata": None,
                "location": {"s3Location": {"uri": "s3://pmml-kb-bucket/raw/archives.pdf"}},
                "content": {"text": "Archive details."},
            },
        ],
    )
    provider = bedrock_provider.BedrockProvider(settings)

    response = await provider.answer(make_request())

    assert len(response.sources) == 2
    c1 = response.sources[0]
    assert c1.title == "PMML Visitor Information"
    assert c1.url == "https://pmml.gov.in/visitor-info"
    assert c1.documentKey == "pmml-doc-001"
    assert c1.sourceType == "webpage"

    c2 = response.sources[1]
    assert c2.title == "Official PMML source"
    assert c2.url is None
    assert c2.documentKey is None
    assert c2.sourceType is None