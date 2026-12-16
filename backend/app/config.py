from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import AliasChoices, Field, model_validator
from functools import lru_cache
from urllib.parse import urlparse

class Settings(BaseSettings):
    # Both paths are tried; the server path is used in production, the local .env
    # is used in development. Later entries override earlier ones if both exist.
    model_config = SettingsConfigDict(
        env_file=["/home/chatbot/PMML-chatbot-main/.env", ".env"],
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )
    
    APP_NAME: str = "pmml-chatbot-api"
    APP_ENV: str = "development"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    APP_LOG_LEVEL: str = "INFO"
    APP_BASE_URL: str = "http://localhost:8000"
    
    AI_PROVIDER: str = "mock"
    KNOWLEDGE_BASE_PATH: str | None = None
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL_ID: str = "gemini-2.5-flash"
    GEMINI_FILE_SEARCH_STORE: str | None = None
    GEMINI_TEMPERATURE: float = 0.1
    GEMINI_MAX_TOKENS: int = 700
    
    CORS_ALLOWED_ORIGINS: list[str] = ["*"]
    CORS_ALLOW_CREDENTIALS: bool = True
    
    DATABASE_URL: str = "sqlite+aiosqlite:///./pmml_chatbot.db"
    SESSION_TTL_MINUTES: int = 60
    MAX_CONTEXT_MESSAGES: int = 10
    MAX_MESSAGE_LENGTH: int = 2000
    MAX_REQUEST_BYTES: int = 1048576
    
    RATE_LIMIT_REQUESTS: int = 60
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    
    AWS_ACCESS_KEY_ID: str | None = None
    AWS_SECRET_ACCESS_KEY: str | None = None
    AWS_REGION: str | None = None
    BEDROCK_KNOWLEDGE_BASE_ID: str | None = None
    BEDROCK_MODEL_ID: str | None = None
    BEDROCK_INFERENCE_PROFILE_ARN: str | None = None
    BEDROCK_GUARDRAIL_ID: str | None = None
    BEDROCK_GUARDRAIL_VERSION: str | None = None
    BEDROCK_NUMBER_OF_RESULTS: int = 5
    BEDROCK_RELEVANCE_THRESHOLD: float = 0.3
    BEDROCK_TEMPERATURE: float = 0.1
    BEDROCK_MAX_TOKENS: int = 700
    BEDROCK_MAX_RETRIES: int = 2

    PMML_BOOKING_URL: str = "https://pmml.gov.in/book-now"
    PMML_PLANETARIUM_BOOKING_URL: str | None = None
    
    SUPPORT_NOTIFICATION_MODE: str = "log"
    SMTP_HOST: str | None = None
    SMTP_PORT: int | None = None
    # The .env template uses SMTP_USERNAME / SUPPORT_EMAIL_FROM / SUPPORT_EMAIL_TO; both
    # spellings are accepted.
    SMTP_USER: str | None = Field(
        default=None, validation_alias=AliasChoices("SMTP_USER", "SMTP_USERNAME")
    )
    SMTP_PASSWORD: str | None = None
    # Port 465 uses implicit TLS; any other port (587) upgrades with STARTTLS when true.
    SMTP_USE_TLS: bool = True
    SMTP_FROM_EMAIL: str | None = Field(
        default=None, validation_alias=AliasChoices("SMTP_FROM_EMAIL", "SUPPORT_EMAIL_FROM")
    )
    SUPPORT_TEAM_EMAIL: str | None = Field(
        default=None, validation_alias=AliasChoices("SUPPORT_TEAM_EMAIL", "SUPPORT_EMAIL_TO")
    )
    
    TRANSCRIPT_RETENTION_DAYS: int = 30
    STORE_CLIENT_IP: bool = False
    REDACT_SENSITIVE_DATA: bool = True
    
    WIDGET_PRIMARY_COLOR: str = "#052356"
    WIDGET_SECONDARY_COLOR: str = "#f37021"

    PMML_CMS_API_BASE_URL: str = "https://admin.pmml.gov.in/api"
    ROUTER_ENABLED: bool = True
    ROUTER_MODEL_ID: str = "global.anthropic.claude-haiku-5-5"
    ROUTER_CONFIDENCE_THRESHOLD: float = 0.80
    ROUTER_MAX_TOKENS: int = 160

    @model_validator(mode='after')
    def validate_bedrock(self) -> 'Settings':
        if self.AI_PROVIDER not in {'mock', 'gemini', 'bedrock'}:
            raise ValueError("AI_PROVIDER must be one of 'mock', 'gemini', or 'bedrock'")

        for name in ("PMML_BOOKING_URL", "PMML_PLANETARIUM_BOOKING_URL"):
            value = getattr(self, name)
            if value is None or value == "":
                continue
            parsed = urlparse(value)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError(f"{name} must be an absolute HTTP or HTTPS URL")

        if self.AI_PROVIDER == 'gemini':
            if not self.GEMINI_API_KEY:
                raise ValueError("Gemini provider requires GEMINI_API_KEY")
            if not isinstance(self.GEMINI_MODEL_ID, str) or not self.GEMINI_MODEL_ID.strip():
                raise ValueError("Gemini provider requires a non-empty GEMINI_MODEL_ID")
            if not 0.0 <= self.GEMINI_TEMPERATURE <= 1.0:
                raise ValueError("GEMINI_TEMPERATURE must be between 0.0 and 1.0")
            if self.GEMINI_MAX_TOKENS <= 0:
                raise ValueError("GEMINI_MAX_TOKENS must be greater than 0")

        if self.AI_PROVIDER == 'bedrock':
            if not self.AWS_REGION:
                raise ValueError("Bedrock provider requires AWS_REGION")
            if not self.BEDROCK_KNOWLEDGE_BASE_ID:
                raise ValueError("Bedrock provider requires BEDROCK_KNOWLEDGE_BASE_ID")
            if not (self.BEDROCK_MODEL_ID or self.BEDROCK_INFERENCE_PROFILE_ARN):
                raise ValueError(
                    "Bedrock provider requires BEDROCK_MODEL_ID or BEDROCK_INFERENCE_PROFILE_ARN"
                )

        if bool(self.BEDROCK_GUARDRAIL_ID) != bool(self.BEDROCK_GUARDRAIL_VERSION):
            raise ValueError(
                "BEDROCK_GUARDRAIL_ID and BEDROCK_GUARDRAIL_VERSION must be supplied together"
            )

        if not 1 <= self.BEDROCK_NUMBER_OF_RESULTS <= 100:
            raise ValueError("BEDROCK_NUMBER_OF_RESULTS must be between 1 and 100")
        if not 0.0 <= self.BEDROCK_RELEVANCE_THRESHOLD <= 1.0:
            raise ValueError("BEDROCK_RELEVANCE_THRESHOLD must be between 0.0 and 1.0")
        if not 0.0 <= self.BEDROCK_TEMPERATURE <= 1.0:
            raise ValueError("BEDROCK_TEMPERATURE must be between 0.0 and 1.0")
        if self.BEDROCK_MAX_TOKENS <= 0:
            raise ValueError("BEDROCK_MAX_TOKENS must be greater than 0")
        if not 0 <= self.BEDROCK_MAX_RETRIES <= 5:
            raise ValueError("BEDROCK_MAX_RETRIES must be between 0 and 5")
        if not 0.0 <= self.ROUTER_CONFIDENCE_THRESHOLD <= 1.0:
            raise ValueError("ROUTER_CONFIDENCE_THRESHOLD must be between 0.0 and 1.0")
        if not 16 <= self.ROUTER_MAX_TOKENS <= 256:
            raise ValueError("ROUTER_MAX_TOKENS must be between 16 and 256")
        if not self.ROUTER_MODEL_ID.strip():
            raise ValueError("ROUTER_MODEL_ID must not be empty")

        return self

@lru_cache
def get_settings() -> Settings:
    return Settings()
