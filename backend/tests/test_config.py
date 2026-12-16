import pytest
from pydantic import ValidationError

from app.config import Settings


def make_settings(**overrides):
    values = {
        "AI_PROVIDER": "mock",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def test_mock_mode_without_aws_settings_succeeds():
    settings = make_settings()

    assert settings.AI_PROVIDER == "mock"
    assert settings.AWS_REGION is None
    assert settings.BEDROCK_MODEL_ID is None
    assert settings.GEMINI_API_KEY is None


def test_invalid_provider_fails():
    with pytest.raises(ValidationError):
        make_settings(AI_PROVIDER="other")


def test_gemini_mode_without_api_key_fails():
    with pytest.raises(ValidationError):
        make_settings(AI_PROVIDER="gemini")


def test_gemini_mode_with_api_key_succeeds_without_aws_settings():
    settings = make_settings(AI_PROVIDER="gemini", GEMINI_API_KEY="test-key")

    assert settings.GEMINI_API_KEY == "test-key"
    assert settings.GEMINI_MODEL_ID == "gemini-2.5-flash"
    assert settings.AWS_REGION is None
    assert settings.BEDROCK_KNOWLEDGE_BASE_ID is None


def test_empty_gemini_model_id_fails():
    with pytest.raises(ValidationError):
        make_settings(
            AI_PROVIDER="gemini",
            GEMINI_API_KEY="test-key",
            GEMINI_MODEL_ID="   ",
        )


def test_empty_gemini_file_search_store_is_allowed():
    settings = make_settings(AI_PROVIDER="gemini", GEMINI_API_KEY="test-key")

    assert settings.GEMINI_FILE_SEARCH_STORE is None


@pytest.mark.parametrize("temperature", [-0.1, 1.1])
def test_invalid_gemini_temperature_fails(temperature):
    with pytest.raises(ValidationError):
        make_settings(
            AI_PROVIDER="gemini",
            GEMINI_API_KEY="test-key",
            GEMINI_TEMPERATURE=temperature,
        )


def test_invalid_gemini_max_tokens_fails():
    with pytest.raises(ValidationError):
        make_settings(
            AI_PROVIDER="gemini",
            GEMINI_API_KEY="test-key",
            GEMINI_MAX_TOKENS=0,
        )


def test_bedrock_mode_without_region_fails():
    with pytest.raises(ValidationError):
        make_settings(
            AI_PROVIDER="bedrock",
            BEDROCK_KNOWLEDGE_BASE_ID="kb-id",
            BEDROCK_MODEL_ID="model-id",
        )


def test_bedrock_mode_without_knowledge_base_id_fails():
    with pytest.raises(ValidationError):
        make_settings(
            AI_PROVIDER="bedrock",
            AWS_REGION="us-east-1",
            BEDROCK_MODEL_ID="model-id",
        )


def test_bedrock_mode_with_model_id_succeeds():
    settings = make_settings(
        AI_PROVIDER="bedrock",
        AWS_REGION="us-east-1",
        BEDROCK_KNOWLEDGE_BASE_ID="kb-id",
        BEDROCK_MODEL_ID="model-id",
    )

    assert settings.BEDROCK_MODEL_ID == "model-id"


def test_bedrock_mode_with_inference_profile_without_model_id_succeeds():
    settings = make_settings(
        AI_PROVIDER="bedrock",
        AWS_REGION="us-east-1",
        BEDROCK_KNOWLEDGE_BASE_ID="kb-id",
        BEDROCK_INFERENCE_PROFILE_ARN="arn:aws:bedrock:us-east-1:123456789012:inference-profile/test",
    )

    assert settings.BEDROCK_MODEL_ID is None
    assert settings.BEDROCK_INFERENCE_PROFILE_ARN.endswith("/test")


def test_guardrail_id_without_version_fails():
    with pytest.raises(ValidationError):
        make_settings(BEDROCK_GUARDRAIL_ID="guardrail-id")


def test_guardrail_version_without_id_fails():
    with pytest.raises(ValidationError):
        make_settings(BEDROCK_GUARDRAIL_VERSION="DRAFT")


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("BEDROCK_NUMBER_OF_RESULTS", 0),
        ("BEDROCK_NUMBER_OF_RESULTS", 101),
        ("BEDROCK_RELEVANCE_THRESHOLD", -0.1),
        ("BEDROCK_RELEVANCE_THRESHOLD", 1.1),
        ("BEDROCK_TEMPERATURE", -0.1),
        ("BEDROCK_TEMPERATURE", 1.1),
        ("BEDROCK_MAX_TOKENS", 0),
        ("BEDROCK_MAX_RETRIES", -1),
        ("BEDROCK_MAX_RETRIES", 6),
    ],
)
def test_invalid_numeric_ranges_fail(setting, value):
    with pytest.raises(ValidationError):
        make_settings(**{setting: value})