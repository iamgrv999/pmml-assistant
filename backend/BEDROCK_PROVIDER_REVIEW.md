# Bedrock Provider Review

Scope: read-only review of the standalone chatbot backend. No AWS calls were made and no packages were installed.

## 1. Already Implemented

- `ProviderRequest` carries the current message, conversation history, language, session ID, and optional page context.
- `ProviderResponse` carries the answer, status, sources, escalation fields, and provider metadata.
- `ChatService` retrieves recent session messages using `MAX_CONTEXT_MESSAGES`, converts them to `{role, content}` dictionaries, and passes them to the selected provider.
- `BedrockProvider` creates separate boto3 clients for:
  - `bedrock-agent-runtime` retrieval.
  - `bedrock-runtime` model inference.
- The Bedrock answer flow currently:
  1. Calls Knowledge Bases `retrieve` with the current message.
  2. Filters retrieval results below score `0.3`.
  3. Builds source objects and concatenated context text.
  4. Calls Bedrock `converse` with one user message containing the context and current question.
  5. Extracts the first text block from the response.
  6. Returns `answered`, `not_found`, or `error` provider responses as applicable.
- Retrieval and model latency metadata is recorded only on the successful Converse path.
- The mock provider has automated tests for direct topic matching, unrelated history, and genuine follow-up history reuse.
- The system prompt file contains appropriate scope and grounding instructions, but the Bedrock provider does not load it.

## 2. Exact Defects or Missing Functionality

### Configuration and prompt handling

- `BEDROCK_NUMBER_OF_RESULTS`, `BEDROCK_TEMPERATURE`, `BEDROCK_MAX_TOKENS`, `BEDROCK_INFERENCE_PROFILE_ARN`, `BEDROCK_GUARDRAIL_ID`, and `BEDROCK_GUARDRAIL_VERSION` are not declared in `app/config.py`.
- Retrieval uses the hard-coded value `numberOfResults: 5` instead of a setting.
- Converse does not send inference configuration, so temperature and maximum token settings cannot be controlled.
- Converse always uses `BEDROCK_MODEL_ID`; `BEDROCK_INFERENCE_PROFILE_ARN` is not supported as an alternative model identifier.
- Guardrail configuration is never sent to Converse.
- `app/prompts/system_prompt.txt` is unused. The provider substitutes a shorter hard-coded system prompt, losing the repository's full policy text.
- The configured `language`, `page_url`, and `page_title` are accepted by `ProviderRequest` but are not used by `BedrockProvider`.

### Conversation behavior

- History is accepted by the provider interface but is not included in the Bedrock Converse `messages` array.
- As a result, Bedrock receives only a synthetic user message containing retrieved context and the current question. It cannot see prior user or assistant turns.
- Retrieval also uses only `request.message`; prior turns cannot influence retrieval or clarify a follow-up question.

### Retrieval and citations

- Every retained retrieval result is converted into a source, but the URL is taken from either `s3Location.uri` or `webLocation.url` without normalization or validation.
- For S3-backed results, the citation is an internal `s3://...` URI, not a public HTTP(S) source URL. Such a URI is not directly useful as a public citation and will not be accepted as a clickable link by the widget's URL validation.
- The source title is `Doc: {uri}`, so it exposes storage details rather than a human-readable document title.
- `res['content']['text']` is accessed directly. A retrieval result without that shape raises `KeyError` or `TypeError` and is not converted into a controlled provider response.
- Results with scores below `0.3` are silently discarded. There is no configured or documented threshold setting.
- If retrieval returns results but all are below the threshold, the response is `not_found` without an explicit escalation recommendation, relying on later service-level repeated-failure logic.

### Error handling and resilience

- `ClientError` is caught broadly and returned as a generic `error` response. The original error code, request ID, retryability, and useful provider metadata are discarded.
- AWS throttling is not specifically handled and there is no retry/backoff policy.
- Access denied is not specifically handled; it follows the same generic error path.
- Timeouts are not handled. `ReadTimeoutError` is imported but never caught, and other network/transport exceptions also escape the provider.
- Malformed retrieval or Converse responses are not handled. Missing keys, empty content arrays, non-text content blocks, or unexpected types can raise exceptions from the async request path.
- The provider does not set latency metadata on retrieval failures, low-score no-answer responses, or caught AWS errors.
- The `BedrockProvider` constructor creates boto3 clients immediately. Credential/configuration failures during client creation are outside `answer()`'s error handling.

### Readiness

- `readiness()` calls `self.model_client.list_foundation_models()`.
- `self.model_client` is a `bedrock-runtime` client. `list_foundation_models` is a Bedrock control-plane operation, not a Bedrock Runtime operation, so this is not a valid readiness call for that client.
- The method catches all exceptions and returns `False`, masking the invalid client/API pairing.
- It does not verify the configured knowledge base or retrieval client, even though normal answers require both clients.

### Async execution

- `answer()` is declared `async`, but `retrieve()` and `converse()` are synchronous boto3 calls made directly on the event-loop thread.
- These calls can block the FastAPI event loop during network latency, retries, or SDK credential resolution. The same issue applies to the synchronous readiness call if invoked from an async request path.
- No thread offload or asynchronous AWS client is used.

## 3. Does Conversation History Reach the Provider?

Yes. `ChatService.process_chat()` loads recent messages and passes them as `history` in `ProviderRequest`. The selected provider therefore receives history through the provider interface.

The current history is limited by `Settings.MAX_CONTEXT_MESSAGES`, whose default is `10`. The current user message is persisted before recent messages are loaded, so the history passed to the provider includes the current user turn as well as prior stored turns, subject to repository ordering behavior.

## 4. Does Conversation History Reach Bedrock Converse?

No. `BedrockProvider.answer()` constructs:

```python
messages=[{'role': 'user', 'content': [{'text': user_msg}]}]
```

It never reads `request.history`. Bedrock Converse receives one synthetic user turn only.

## 5. Bedrock Setting Usage

| Setting | Declared in `Settings`? | Used? | Current behavior |
|---|---:|---:|---|
| `BEDROCK_NUMBER_OF_RESULTS` | No | No | Retrieval hard-codes `5`. |
| `BEDROCK_TEMPERATURE` | No | No | No `inferenceConfig.temperature` is sent. |
| `BEDROCK_MAX_TOKENS` | No | No | No `inferenceConfig.maxTokens` is sent. |
| `BEDROCK_INFERENCE_PROFILE_ARN` | No | No | Converse always uses `BEDROCK_MODEL_ID`. |
| `BEDROCK_GUARDRAIL_ID` | No | No | No `guardrailConfig` is sent. |
| `BEDROCK_GUARDRAIL_VERSION` | No | No | No `guardrailConfig` is sent. |

The Bedrock validator currently requires only `AWS_REGION`, `BEDROCK_KNOWLEDGE_BASE_ID`, and `BEDROCK_MODEL_ID` when `AI_PROVIDER=bedrock`.

## 6. Do boto3 Calls Block the Async FastAPI Event Loop?

Yes. `retrieve()`, `converse()`, and `list_foundation_models()` are synchronous boto3 methods called from `async` methods without `asyncio.to_thread`, an executor, or an async AWS client. Network waits and SDK retries therefore occupy the event-loop thread.

## 7. AWS Throttling, Timeout, Access Denied, and Malformed Responses

- **Throttling:** Not specifically handled. A throttling `ClientError` becomes the same generic `error` response; there is no retry/backoff.
- **Timeout:** Not handled. `ReadTimeoutError` is imported but unused, and the exception would escape unless it happened to be wrapped as a `ClientError`.
- **Access denied:** Caught only by the broad `ClientError` handler and reduced to a generic error response. There is no distinct status/reason or operational metadata.
- **Malformed responses:** Not handled. Direct indexing such as `res['content']['text']` and `conv_resp['output']['message']['content'][0]['text']` can raise `KeyError`, `IndexError`, `TypeError`, or similar exceptions.

## 8. Readiness API Validity

No. The provider creates `self.model_client` from `bedrock-runtime` and calls `list_foundation_models()`, which belongs to the Bedrock control-plane client rather than the runtime client. The broad exception handler makes this look like an ordinary not-ready result instead of exposing the API mismatch. Readiness also omits the knowledge-base retrieval client.

## 9. Citation URL Type

Citations are not guaranteed to be public source URLs. The provider prefers:

1. `location.s3Location.uri`, usually an internal `s3://` URI.
2. `location.webLocation.url`, when available.
3. The literal string `Unknown` when neither exists.

No public URL mapping, presigned URL generation, or filtering to HTTP(S) URLs is implemented. Therefore S3-backed citations currently expose internal S3 locations, and `Unknown` can be returned as a source URL.

## 10. Existing Bedrock Provider Tests

There are no tests specifically for `BedrockProvider`.

Existing backend tests cover:

- `tests/test_mock_provider.py`: mock provider topic matching, unrelated history, and follow-up history behavior.
- `tests/test_chat.py`: a general chat request, empty-message validation, and a placeholder test for oversized messages.
- `tests/test_health.py`: health and readiness endpoints under the default mock provider.
- `tests/test_escalations.py`: escalation endpoint validation.
- `tests/test_security.py`: injection/security helper behavior.
- `tests/test_sessions.py`: session behavior.
- `tests/conftest.py`: database and HTTP client fixtures.

None of these tests instantiate Bedrock clients, stub `retrieve` or `converse`, verify Bedrock request payloads, exercise Bedrock error handling, validate readiness against AWS APIs, or inspect citation URL behavior. The existing readiness test explicitly expects the configured provider to be `mock`.

## 11. Ordered Repair Plan Without AWS Credentials

1. **Add configuration fields and validation.** Add typed settings and defaults for result count, temperature, max tokens, inference profile ARN, and guardrail ID/version. Validate mutually required combinations locally without contacting AWS.
2. **Load and use the system prompt.** Read `app/prompts/system_prompt.txt` from a stable package-relative path, and add a small unit test for prompt loading or prompt inclusion.
3. **Define the history translation contract.** Exclude the current duplicate turn if appropriate, preserve only valid Bedrock roles, and build a Converse `messages` list containing prior turns plus the current user turn. Add payload assertions with mocked clients.
4. **Use all configured inference controls.** Build `inferenceConfig`, select the inference profile ARN when configured, and add `guardrailConfig` only when its required values are present. Test request dictionaries without AWS credentials.
5. **Move synchronous boto3 work off the event loop.** Use `asyncio.to_thread` or a carefully managed executor around retrieval, Converse, and readiness calls. Add a unit test that verifies the blocking callable is offloaded or that the async wrapper yields correctly.
6. **Harden response parsing and source normalization.** Safely parse optional retrieval/content fields, preserve useful document IDs and titles, and return only public HTTP(S) citation URLs. Decide explicitly how internal S3 documents map to public URLs; otherwise omit their clickable URL while retaining a safe title.
7. **Implement explicit error classification.** Add offline tests for throttling, timeouts, access denied, transport failures, and malformed responses using `botocore.stub.Stubber`, mocked clients, and synthetic exceptions. Preserve retryability and safe diagnostic metadata.
8. **Add bounded retry/backoff for retryable AWS failures.** Keep retries testable with injected sleep/backoff and ensure non-retryable errors fail promptly.
9. **Replace readiness with a valid lightweight check.** Use an operation supported by the selected client, or separately check the runtime and knowledge-base clients with mocked responses. Add tests for ready, denied, timeout, and invalid configuration states.
10. **Run the backend test suite and static checks offline.** Confirm the new Bedrock tests use no credentials and no live endpoints; separately document that only mocked/stubbed behavior has been tested.
