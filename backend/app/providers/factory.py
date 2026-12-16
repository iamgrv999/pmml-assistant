from app.config import Settings
from app.providers.base import AIProvider

_provider_instance: AIProvider | None = None

def create_provider(settings: Settings) -> AIProvider:
    global _provider_instance
    if _provider_instance is not None:
        return _provider_instance
        
    if settings.AI_PROVIDER == "mock":
        from app.providers.mock_provider import MockProvider

        _provider_instance = MockProvider(settings)
    elif settings.AI_PROVIDER == "gemini":
        from app.providers.gemini_provider import GeminiProvider

        _provider_instance = GeminiProvider(settings)
    elif settings.AI_PROVIDER == "bedrock":
        from app.providers.bedrock_provider import BedrockProvider

        _provider_instance = BedrockProvider(settings)
    else:
        raise ValueError(f"Unknown AI provider: {settings.AI_PROVIDER}")
        
    return _provider_instance
