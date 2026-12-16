import asyncio
import math
import posixpath
import re
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

from google import genai
from google.genai import types

from app.config import Settings
from app.providers.base import AIProvider, ProviderRequest, ProviderResponse, Source

SYSTEM_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "system_prompt.txt"
SAFE_ERROR_ANSWER = "The chatbot service is temporarily unavailable. You can raise a support request for further assistance."
NOT_FOUND_ANSWER = "I could not find this information in the approved PMML content. You can raise a support request for further assistance."
CONFIG_ERROR_ANSWER = "The chatbot knowledge source is not configured. You can raise a support request for further assistance."


class GeminiProvider(AIProvider):
    def __init__(self, settings: Settings):
        self.settings = settings
        try:
            self.system_prompt = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise RuntimeError(f"Unable to read system prompt: {SYSTEM_PROMPT_PATH}") from exc
        if not self.system_prompt:
            raise RuntimeError(f"System prompt is empty: {SYSTEM_PROMPT_PATH}")

        self.client = genai.Client(api_key=settings.GEMINI_API_KEY)

    def _error_response(self, operation: str, error_category: str, start_time: float) -> ProviderResponse:
        return ProviderResponse(
            answer=SAFE_ERROR_ANSWER,
            status="error",
            sources=[],
            escalation_recommended=True,
            escalation_reason="The Gemini service is temporarily unavailable.",
            provider_metadata={
                "provider": "gemini",
                "operation": operation,
                "error_category": error_category,
                "latency_ms": int((time.time() - start_time) * 1000),
            },
        )

    def _not_found_response(self) -> ProviderResponse:
        return ProviderResponse(
            answer=NOT_FOUND_ANSWER,
            status="not_found",
            sources=[],
            escalation_recommended=True,
            escalation_reason="No relevant approved content was found.",
            provider_metadata={"provider": "gemini", "grounded": False, "citation_count": 0},
        )

    def _config_error_response(self) -> ProviderResponse:
        return ProviderResponse(
            answer=CONFIG_ERROR_ANSWER,
            status="error",
            sources=[],
            escalation_recommended=True,
            escalation_reason="The Gemini File Search store is not configured.",
            provider_metadata={"provider": "gemini", "operation": "generate_content"},
        )

    def _build_contents(self, request: ProviderRequest) -> list[dict]:
        history = []
        for entry in request.history:
            if not isinstance(entry, dict) or entry.get("role") not in {"user", "assistant"}:
                continue
            content = entry.get("content")
            if not isinstance(content, str) or not content.strip():
                continue
            history.append({"role": entry["role"], "text": content.strip()})

        if (
            history
            and history[-1]["role"] == "user"
            and history[-1]["text"].strip().casefold() == request.message.strip().casefold()
        ):
            history.pop()

        max_history = self.settings.MAX_CONTEXT_MESSAGES
        history = history[-max_history:] if max_history > 0 else []
        contents = [
            {
                "role": "model" if entry["role"] == "assistant" else "user",
                "parts": [{"text": entry["text"]}],
            }
            for entry in history
        ]
        message = request.message
        if request.event_context:
            message = f"{request.event_context}\n\nUser Question: {message}"
        contents.append({"role": "user", "parts": [{"text": message}]})
        return contents

    @staticmethod
    def _field(value: object, name: str, default=None):
        if isinstance(value, dict):
            return value.get(name, default)
        return getattr(value, name, default)

    @staticmethod
    def _clean(value: object, limit: int = 300) -> str | None:
        if not isinstance(value, str):
            return None
        cleaned = re.sub(r"\s+", " ", value).strip()
        return cleaned[:limit].rstrip() or None

    def _source_from_chunk(self, chunk: object) -> Source | None:
        context = self._field(chunk, "retrieved_context")
        web = self._field(chunk, "web")
        item = context or web or chunk
        uri = self._field(item, "uri") or self._field(item, "url")
        title = self._clean(self._field(item, "title"), 200)
        if not title and isinstance(uri, str) and uri.startswith("http"):
            title = self._clean(posixpath.basename(urlparse(uri).path), 200)
        if not title and isinstance(uri, str) and uri.startswith("gs://"):
            title = self._clean(unquote(posixpath.basename(urlparse(uri).path)), 200)
        title = title or "PMML document"
        public_url = uri if isinstance(uri, str) and uri.startswith(("https://", "http://")) else None
        if not public_url and not title:
            return None
        return Source(title=title, url=public_url, excerpt=self._clean(self._field(item, "text")))

    def _extract_response(self, response: object) -> tuple[str | None, list[Source]]:
        text = self._field(response, "text")
        if not isinstance(text, str) or not text.strip():
            candidates = self._field(response, "candidates", [])
            if isinstance(candidates, list) and candidates:
                parts = self._field(candidates[0], "content")
                parts = self._field(parts, "parts", [])
                if isinstance(parts, list):
                    text = "".join(
                        part_text
                        for part_text in (self._field(part, "text") for part in parts)
                        if isinstance(part_text, str)
                    )
        grounding = None
        candidates = self._field(response, "candidates", [])
        if isinstance(candidates, list) and candidates:
            grounding = self._field(candidates[0], "grounding_metadata")
        chunks = self._field(grounding, "grounding_chunks", [])
        if not isinstance(chunks, list):
            chunks = []
        sources = []
        seen = set()
        for chunk in chunks:
            source = self._source_from_chunk(chunk)
            if not source:
                continue
            key = (source.url or source.title.casefold())
            if key not in seen:
                seen.add(key)
                sources.append(source)
        return text.strip() if isinstance(text, str) and text.strip() else None, sources

    async def answer(self, request: ProviderRequest) -> ProviderResponse:
        if not self.settings.GEMINI_FILE_SEARCH_STORE and not request.event_context:
            return self._config_error_response()

        start_time = time.time()
        config = types.GenerateContentConfig(
            system_instruction=self.system_prompt,
            temperature=self.settings.GEMINI_TEMPERATURE,
            max_output_tokens=self.settings.GEMINI_MAX_TOKENS,
            tools=(
                []
                if request.event_context
                else [types.Tool(file_search=types.FileSearch(
                    file_search_store_names=[self.settings.GEMINI_FILE_SEARCH_STORE]
                ))]
            ),
        )
        try:
            response = await asyncio.to_thread(
                self.client.models.generate_content,
                model=self.settings.GEMINI_MODEL_ID,
                contents=self._build_contents(request),
                config=config,
            )
            answer, sources = self._extract_response(response)
            if not answer or (not sources and not request.event_context):
                return self._not_found_response()
            return ProviderResponse(
                answer=answer,
                status="answered",
                sources=sources,
                provider_metadata={
                    "provider": "gemini",
                    "grounded": True,
                    "citation_count": len(sources),
                    "latency_ms": int((time.time() - start_time) * 1000),
                },
            )
        except Exception:
            return self._error_response("generate_content", "provider_error", start_time)

    async def readiness(self) -> bool:
        if not self.settings.GEMINI_FILE_SEARCH_STORE:
            return False
        try:
            store = await asyncio.to_thread(
                self.client.file_search_stores.get,
                name=self.settings.GEMINI_FILE_SEARCH_STORE,
            )
            return store is not None
        except Exception:
            return False
