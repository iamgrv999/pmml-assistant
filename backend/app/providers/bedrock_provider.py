import time
import json
import asyncio
import boto3
import logging
import math
import posixpath
import re
import queue
import threading
from pathlib import Path
from botocore.exceptions import (
    ClientError,
    ConnectionClosedError,
    ConnectTimeoutError,
    EndpointConnectionError,
    ReadTimeoutError,
)
from numbers import Real
from urllib.parse import unquote, urlparse, urlunparse
from app.config import Settings
from app.providers.base import AIProvider, ProviderRequest, ProviderResponse, Source

logger = logging.getLogger(__name__)
STREAM_SENTINEL = object()

SYSTEM_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "system_prompt.txt"
TRANSIENT_CLIENT_ERROR_CODES = {
    'ThrottlingException',
    'TooManyRequestsException',
    'ServiceUnavailableException',
    'InternalServerException',
    'ModelTimeoutException',
}
TRANSIENT_TRANSPORT_ERRORS = (
    ReadTimeoutError,
    ConnectTimeoutError,
    EndpointConnectionError,
    ConnectionClosedError,
)


class BedrockProvider(AIProvider):
    def __init__(self, settings: Settings):
        self.settings = settings
        try:
            self.system_prompt = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise RuntimeError(f"Unable to read system prompt: {SYSTEM_PROMPT_PATH}") from exc

        if not self.system_prompt:
            raise RuntimeError(f"System prompt is empty: {SYSTEM_PROMPT_PATH}")

        self._sleep = asyncio.sleep
        self.kb_client = boto3.client(
            'bedrock-agent-runtime',
            region_name=settings.AWS_REGION,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        )
        self.model_client = boto3.client(
            'bedrock-runtime',
            region_name=settings.AWS_REGION,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        )

    def _build_converse_messages(
        self, request: ProviderRequest, context_text: str
    ) -> list[dict]:
        valid_history = []
        for entry in request.history:
            if not isinstance(entry, dict) or entry.get('role') not in {'user', 'assistant'}:
                continue

            content = entry.get('content')
            if not isinstance(content, str) or not content.strip():
                continue

            valid_history.append({
                'role': entry['role'],
                'content': content.strip(),
            })

        normalized_message = request.message.strip().casefold()
        if (
            valid_history
            and valid_history[-1]['role'] == 'user'
            and valid_history[-1]['content'].casefold() == normalized_message
        ):
            valid_history.pop()

        max_history = self.settings.MAX_CONTEXT_MESSAGES
        valid_history = valid_history[-max_history:] if max_history > 0 else []

        if valid_history and valid_history[0]['role'] == 'assistant':
            valid_history.pop(0)

        merged_history = []
        for entry in valid_history:
            if merged_history and merged_history[-1]['role'] == entry['role']:
                merged_history[-1]['content'] += f"\n{entry['content']}"
            else:
                merged_history.append(entry.copy())

        if request.event_context:
            sections = [f"<cms_data>\n{request.event_context}\n</cms_data>"]
            if context_text:
                sections.insert(
                    0,
                    "Use cms_data for live PMML listings, dates, documents and links. "
                    "Use knowledge_base for background, visiting information and policies.",
                )
                sections.append(f"<knowledge_base>\n{context_text}\n</knowledge_base>")
            supplied_context = "\n\n".join(sections)
        else:
            supplied_context = context_text
        current_message = (
            f"<context>\n{supplied_context}\n</context>\n\n"
            f"Respond in the same language as this user message.\n"
            f"User Question: {request.message}"
        )
        if merged_history and merged_history[-1]['role'] == 'user':
            merged_history[-1]['content'] += f"\n{current_message}"
        else:
            merged_history.append({'role': 'user', 'content': current_message})

        return [
            {'role': entry['role'], 'content': [{'text': entry['content']}]}
            for entry in merged_history
        ]

    def _guardrail_intervened(self, response: dict) -> bool:
        if response.get('stopReason') == 'guardrail_intervened':
            return True

        blocking_actions = {'block', 'blocked', 'intervened', 'guardrail_intervened'}

        def contains_blocking_action(value):
            if isinstance(value, dict):
                for key, nested_value in value.items():
                    normalized_key = str(key).casefold()
                    if normalized_key in {'action', 'assessmentaction', 'guardrailaction'}:
                        if (
                            isinstance(nested_value, str)
                            and nested_value.casefold().replace('-', '_').replace(' ', '_')
                            in blocking_actions
                        ):
                            return True
                    if normalized_key in {'block', 'blocked'} and nested_value is True:
                        return True
                    if contains_blocking_action(nested_value):
                        return True
            elif isinstance(value, list):
                return any(contains_blocking_action(item) for item in value)
            return False

        return contains_blocking_action(response.get('trace'))

    def _parse_retrieval_result(self, result: object) -> tuple[str, Source] | None:
        if not isinstance(result, dict):
            return None

        score = result.get('score')
        if (
            not isinstance(score, Real)
            or isinstance(score, bool)
            or not math.isfinite(float(score))
            or score < self.settings.BEDROCK_RELEVANCE_THRESHOLD
        ):
            return None

        content = result.get('content')
        if not isinstance(content, dict):
            return None

        text = content.get('text')
        if not isinstance(text, str) or not text.strip():
            return None

        metadata = result.get('metadata')
        if not isinstance(metadata, dict):
            metadata = {}

        def clean_value(value: object, limit: int) -> str | None:
            if not isinstance(value, str):
                return None
            cleaned = re.sub(r'\s+', ' ', value).strip()
            return cleaned[:limit].rstrip() or None

        title = None
        for key in ('title', 'document_title', 'source_title'):
            title = clean_value(metadata.get(key), 200)
            if title:
                break

        location = result.get('location')
        if not isinstance(location, dict):
            location = {}
        s3_location = location.get('s3Location')
        s3_uri = s3_location.get('uri') if isinstance(s3_location, dict) else None
        filename = None
        if isinstance(s3_uri, str) and s3_uri.startswith('s3://'):
            filename = unquote(posixpath.basename(urlparse(s3_uri).path.rstrip('/')))
        if filename and filename.casefold().endswith('.json'):
            return None

        title = title or 'Official PMML source'

        public_url = None
        for key in ('source_url', 'public_url', 'url'):
            candidate = clean_value(metadata.get(key), 2048)
            if candidate:
                parsed = urlparse(candidate)
                if parsed.scheme in {'https', 'http'} and parsed.netloc and not parsed.username and not parsed.password:
                    public_url = urlunparse((
                        parsed.scheme.lower(),
                        parsed.netloc.lower(),
                        parsed.path.rstrip('/') or '/',
                        parsed.params,
                        parsed.query,
                        '',
                    ))
                    break

        document_key = None
        for key in ('document_key', 'documentKey', 'document_id', 'documentId'):
            document_key = clean_value(metadata.get(key), 200)
            if document_key:
                break

        source_type = None
        for key in ('source_type', 'sourceType'):
            source_type = clean_value(metadata.get(key), 100)
            if source_type:
                break

        excerpt = clean_value(text, 250)
        return text.strip(), Source(
            title=title,
            url=public_url,
            documentKey=document_key,
            sourceType=source_type,
            excerpt=excerpt,
            document_id=document_key,
        )

    def _not_found_response(self, meta: dict) -> ProviderResponse:
        return ProviderResponse(
            answer="I couldn't find information regarding your query. You may contact PMML Support for further assistance.",
            status="not_found",
            sources=[],
            escalation_recommended=True,
            escalation_reason="No relevant approved content was found.",
            provider_metadata=meta,
        )

    async def _execute_aws_operation(self, operation, operation_name: str):
        attempts = 0
        max_retries = self.settings.BEDROCK_MAX_RETRIES

        while True:
            attempts += 1
            try:
                return await asyncio.to_thread(operation), {
                    'attempts': attempts,
                }
            except ClientError as exc:
                error = exc.response.get('Error', {})
                error_code = error.get('Code') if isinstance(error, dict) else None
                is_transient = error_code in TRANSIENT_CLIENT_ERROR_CODES
                if is_transient and attempts <= max_retries:
                    delay = min(0.25 * (2 ** (attempts - 1)), 2.0)
                    await self._sleep(delay)
                    continue

                if error_code in {'AccessDeniedException', 'UnauthorizedException'}:
                    error_category = 'access_denied'
                elif is_transient:
                    error_category = 'transient_failure'
                else:
                    error_category = 'non_retryable'
                return None, {
                    'operation': operation_name,
                    'error_category': error_category,
                    'retryable': is_transient,
                    'attempts': attempts,
                }
            except TRANSIENT_TRANSPORT_ERRORS:
                if attempts <= max_retries:
                    delay = min(0.25 * (2 ** (attempts - 1)), 2.0)
                    await self._sleep(delay)
                    continue

                return None, {
                    'operation': operation_name,
                    'error_category': 'transient_failure',
                    'retryable': True,
                    'attempts': attempts,
                }

    def _service_error_response(
        self,
        operation: str,
        error_category: str,
        retryable: bool,
        attempts: int,
        start_time: float,
    ) -> ProviderResponse:
        reason = (
            "The knowledge retrieval service is currently unavailable."
            if operation == 'retrieve'
            else "The response generation service is currently unavailable."
        )
        metadata = {
            'provider': 'bedrock',
            'operation': operation,
            'error_category': error_category,
            'retryable': retryable,
            'attempts': attempts,
            'latency_ms': int((time.time() - start_time) * 1000),
        }
        return ProviderResponse(
            answer="The chatbot service is temporarily unavailable. You can raise a support request for further assistance.",
            status='error',
            sources=[],
            escalation_recommended=True,
            escalation_reason=reason,
            provider_metadata=metadata,
        )

    @staticmethod
    def _skip_kb(request: ProviderRequest) -> bool:
        """KB retrieval is skipped only for CMS answers that do not need KB context."""
        return bool(request.event_context) and not request.kb_enabled

    @staticmethod
    def _log_context(request: ProviderRequest, results: list) -> None:
        logger.info(
            "bedrock context cms_context=%s kb_enabled=%s kb_results=%s",
            bool(request.event_context),
            not BedrockProvider._skip_kb(request),
            len(results),
        )

    def _prepare_converse_request(self, request: ProviderRequest, context_str: str):
        return {
            'modelId': (
                self.settings.BEDROCK_INFERENCE_PROFILE_ARN
                or self.settings.BEDROCK_MODEL_ID
            ),
            'messages': self._build_converse_messages(request, context_str),
            'system': [{'text': self.system_prompt}],
            'inferenceConfig': {
                'temperature': self.settings.BEDROCK_TEMPERATURE,
                'maxTokens': self.settings.BEDROCK_MAX_TOKENS,
            }
        }

    async def stream_answer(self, request: ProviderRequest, event_queue=None):
        start_time = time.time()
        meta = {"provider": "bedrock"}
        try:
            if self._skip_kb(request):
                retrieve_resp = {"retrievalResults": []}
            else:
                retrieve_resp, retrieve_meta = await self._execute_aws_operation(
                    lambda: self.kb_client.retrieve(
                        knowledgeBaseId=self.settings.BEDROCK_KNOWLEDGE_BASE_ID,
                        retrievalQuery={'text': request.message},
                        retrievalConfiguration={'vectorSearchConfiguration': {'numberOfResults': self.settings.BEDROCK_NUMBER_OF_RESULTS}},
                    ),
                    'retrieve',
                )
                if retrieve_resp is None:
                    return self._service_error_response(start_time=start_time, **retrieve_meta)

            results = retrieve_resp.get('retrievalResults', [])
            self._log_context(request, results)
            if not results and not request.event_context:
                response = self._not_found_response(meta)

                if event_queue is not None:
                    event_queue.put({
                        "type": "complete",
                        "response": response
                    })
                    event_queue.put(STREAM_SENTINEL)
                    return None

                return response


            sources = []
            context_texts = []
            seen_sources = set()
            source_candidates = []
            for result in sorted(
                results,
                key=lambda item: float(item.get('score', 0))
                if isinstance(item, dict) and isinstance(item.get('score'), Real)
                else 0,
                reverse=True,
            ):
                parsed = self._parse_retrieval_result(result)
                if not parsed:
                    continue
                text, source = parsed
                context_texts.append(text)
                source_candidates.append(source)

            for source in source_candidates:
                if source.url:
                    parsed_url = urlparse(source.url)
                    if parsed_url.scheme and parsed_url.netloc:
                        source_key = (
                            'url',
                            parsed_url.scheme.casefold(),
                            parsed_url.netloc.casefold(),
                            parsed_url.path.rstrip('/').casefold(),
                            parsed_url.query,
                        )
                    else:
                        source_key = ('url', source.url.strip().casefold())
                elif source.documentKey:
                    source_key = ('documentKey', source.documentKey.casefold())
                elif source.document_id:
                    source_key = ('document_id', source.document_id.casefold())
                else:
                    source_key = ('title', source.title.casefold())
                if source_key not in seen_sources and len(sources) < 3:
                    seen_sources.add(source_key)
                    sources.append(source)

            if not context_texts and not request.event_context:
                response = self._not_found_response(meta)

                if event_queue is not None:
                    event_queue.put({
                        "type": "complete",
                        "response": response
                    })
                    event_queue.put(STREAM_SENTINEL)
                    return None

                return response

            context_str = "\n\n".join(context_texts)
            converse_request = self._prepare_converse_request(request, context_str)
            if (
                self.settings.BEDROCK_GUARDRAIL_ID
                and self.settings.BEDROCK_GUARDRAIL_VERSION
            ):
                converse_request['guardrailConfig'] = {
                    'guardrailIdentifier': self.settings.BEDROCK_GUARDRAIL_ID,
                    'guardrailVersion': self.settings.BEDROCK_GUARDRAIL_VERSION,
                    'trace': 'enabled',
                }

            final_answer_parts = []
            output_queue = event_queue or queue.Queue()
            worker_done = threading.Event()

            def put(item):
                output_queue.put(item)

            def worker():
                first_delta = False
                delta_count = 0
                worker_response = None
                try:
                    response = self.model_client.converse_stream(**converse_request)
                    stream = response.get('stream') if isinstance(response, dict) else None
                    if stream is None:
                        raise ValueError('missing stream')

                    for event in stream:
                        if not isinstance(event, dict):
                            raise ValueError('malformed stream event')
                        if 'contentBlockDelta' in event:
                            block = event.get('contentBlockDelta')
                            delta = block.get('delta') if isinstance(block, dict) else None
                            text = delta.get('text') if isinstance(delta, dict) else None
                            if isinstance(text, str) and text:
                                final_answer_parts.append(text)
                                delta_count += 1
                                first_delta = True
                                put({'type': 'delta', 'text': text})
                        elif 'messageStop' in event:
                            stop = event.get('messageStop')
                            if isinstance(stop, dict):
                                meta['stop_reason'] = stop.get('stopReason')
                        elif 'metadata' in event:
                            if isinstance(event.get('metadata'), dict):
                                meta['metadata'] = event['metadata']
                        elif any(key in event for key in (
                            'messageStart', 'contentBlockStart', 'contentBlockStop'
                        )):
                            continue
                        elif any(key in event for key in (
                            'internalServerException', 'modelStreamErrorException',
                            'throttlingException', 'serviceUnavailableException',
                            'validationException',
                        )):
                            error_key = next(key for key in event if key in {
                                'internalServerException', 'modelStreamErrorException',
                                'throttlingException', 'serviceUnavailableException',
                                'validationException',
                            })
                            categories = {
                                'throttlingException': 'throttled',
                                'validationException': 'validation_error',
                                'internalServerException': 'service_unavailable',
                                'serviceUnavailableException': 'service_unavailable',
                                'modelStreamErrorException': 'unknown_provider_error',
                            }
                            worker_response = self._service_error_response(
                                operation='converse_stream',
                                error_category=categories[error_key],
                                retryable=categories[error_key] in {'throttled', 'service_unavailable'},
                                attempts=1,
                                start_time=start_time,
                            )
                            break

                    answer_text = ''.join(final_answer_parts)
                    if worker_response is None:
                        if not answer_text:
                            worker_response = self._service_error_response(
                                operation='converse_stream',
                                error_category='malformed_stream',
                                retryable=False,
                                attempts=1,
                                start_time=start_time,
                            )
                        else:
                            meta['latency_ms'] = int((time.time() - start_time) * 1000)
                            worker_response = ProviderResponse(
                                answer=answer_text,
                                status='answered',
                                sources=sources,
                                provider_metadata={**meta, 'first_delta': first_delta, 'delta_count': delta_count},
                            )
                    if worker_response.status == 'answered':
                        output_queue.put({'type': 'complete', 'response': worker_response})
                    else:
                        output_queue.put({'type': 'error', 'response': worker_response})
                except ClientError as exc:
                    error = exc.response.get('Error', {}) if isinstance(exc.response, dict) else {}
                    code = error.get('Code') if isinstance(error, dict) else None
                    category = 'access_denied' if code in {'AccessDeniedException', 'UnauthorizedException'} else 'unknown_provider_error'
                    worker_response = self._service_error_response(
                        operation='converse_stream', error_category=category,
                        retryable=False, attempts=1, start_time=start_time,
                    )
                    output_queue.put({'type': 'error', 'response': worker_response})
                except Exception:
                    worker_response = self._service_error_response(
                        operation='converse_stream', error_category='worker_error',
                        retryable=False, attempts=1, start_time=start_time,
                    )
                    output_queue.put({'type': 'error', 'response': worker_response})
                finally:
                    output_queue.put(STREAM_SENTINEL)
                    worker_done.set()

            thread = threading.Thread(target=worker, daemon=True)
            thread.start()

            if event_queue is not None:
                while not worker_done.is_set():
                    await asyncio.sleep(0.01)
                return None

            result = None
            while True:
                item = await asyncio.to_thread(output_queue.get)
                if item is STREAM_SENTINEL:
                    return result
                if item.get('type') in {'complete', 'error'}:
                    result = item.get('response')

        except ClientError:
            return self._service_error_response(
                operation='converse_stream', error_category='unknown_provider_error',
                retryable=False, attempts=1, start_time=start_time,
            )

    async def answer(self, request: ProviderRequest) -> ProviderResponse:
        start_time = time.time()
        meta = {"provider": "bedrock"}
        try:
            if self._skip_kb(request):
                retrieve_resp = {"retrievalResults": []}
            else:
                retrieve_resp, retrieve_meta = await self._execute_aws_operation(
                    lambda: self.kb_client.retrieve(
                        knowledgeBaseId=self.settings.BEDROCK_KNOWLEDGE_BASE_ID,
                        retrievalQuery={'text': request.message},
                        retrievalConfiguration={
                            'vectorSearchConfiguration': {
                                'numberOfResults': self.settings.BEDROCK_NUMBER_OF_RESULTS
                            }
                        }
                    ),
                    'retrieve',
                )
                if retrieve_resp is None:
                    return self._service_error_response(start_time=start_time, **retrieve_meta)

            results = retrieve_resp.get('retrievalResults', [])
            self._log_context(request, results)
            if not results and not request.event_context:
                return self._not_found_response(meta)

            sources = []
            context_texts = []
            seen_sources = set()
            source_candidates = []
            for result in sorted(
                results,
                key=lambda item: float(item.get('score', 0))
                if isinstance(item, dict) and isinstance(item.get('score'), Real)
                else 0,
                reverse=True,
            ):
                parsed = self._parse_retrieval_result(result)
                if not parsed:
                    continue
                text, source = parsed
                context_texts.append(text)
                source_candidates.append(source)

            for source in source_candidates:
                if source.url:
                    parsed_url = urlparse(source.url)
                    if parsed_url.scheme and parsed_url.netloc:
                        source_key = (
                            'url',
                            parsed_url.scheme.casefold(),
                            parsed_url.netloc.casefold(),
                            parsed_url.path.rstrip('/').casefold(),
                            parsed_url.query,
                        )
                    else:
                        source_key = ('url', source.url.strip().casefold())
                elif source.documentKey:
                    source_key = ('documentKey', source.documentKey.casefold())
                elif source.document_id:
                    source_key = ('document_id', source.document_id.casefold())
                else:
                    source_key = ('title', source.title.casefold())
                if source_key not in seen_sources and len(sources) < 3:
                    seen_sources.add(source_key)
                    sources.append(source)

            if not context_texts and not request.event_context:
                return self._not_found_response(meta)

            context_str = "\n\n".join(context_texts)
            converse_request = {
                'modelId': (
                    self.settings.BEDROCK_INFERENCE_PROFILE_ARN
                    or self.settings.BEDROCK_MODEL_ID
                ),
                'messages': self._build_converse_messages(request, context_str),
                'system': [{'text': self.system_prompt}],
                'inferenceConfig': {
                    'temperature': self.settings.BEDROCK_TEMPERATURE,
                    'maxTokens': self.settings.BEDROCK_MAX_TOKENS,
                }
            }
            if (
                self.settings.BEDROCK_GUARDRAIL_ID
                and self.settings.BEDROCK_GUARDRAIL_VERSION
            ):
                converse_request['guardrailConfig'] = {
                    'guardrailIdentifier': self.settings.BEDROCK_GUARDRAIL_ID,
                    'guardrailVersion': self.settings.BEDROCK_GUARDRAIL_VERSION,
                    'trace': 'enabled',
                }

            conv_resp, converse_meta = await self._execute_aws_operation(
                lambda: self.model_client.converse(**converse_request),
                'converse',
            )
            if conv_resp is None:
                return self._service_error_response(start_time=start_time, **converse_meta)

            if self._guardrail_intervened(conv_resp):
                return ProviderResponse(
                    answer="I’m unable to help with that request. You may submit a support enquiry if you need further assistance.",
                    status="blocked",
                    sources=[],
                    escalation_recommended=True,
                    escalation_reason="The request was blocked by the configured safety controls.",
                    provider_metadata={
                        'provider': 'bedrock',
                        'guardrail_intervened': True,
                    },
                )

            try:
                answer = conv_resp['output']['message']['content'][0]['text']
                if not isinstance(answer, str) or not answer:
                    raise ValueError('malformed response')
            except (IndexError, KeyError, TypeError, ValueError):
                return self._service_error_response(
                    operation='converse',
                    error_category='malformed_response',
                    retryable=False,
                    attempts=converse_meta['attempts'],
                    start_time=start_time,
                )
            meta['latency_ms'] = int((time.time() - start_time) * 1000)
            return ProviderResponse(answer=answer, status='answered', sources=sources, provider_metadata=meta)

        except ClientError as exc:
            return ProviderResponse(
                "An error occurred connecting to the AI provider.",
                "error",
                provider_metadata=meta,
            )

    async def readiness(self) -> bool:
        try:
            response = await asyncio.to_thread(
                self.kb_client.retrieve,
                knowledgeBaseId=self.settings.BEDROCK_KNOWLEDGE_BASE_ID,
                retrievalQuery={'text': 'PMML'},
                retrievalConfiguration={
                    'vectorSearchConfiguration': {
                        'numberOfResults': 1,
                    }
                },
            )
            return isinstance(response, dict)
        except Exception:
            return False
