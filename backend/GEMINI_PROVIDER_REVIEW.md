# Gemini Provider Review

Scope: `backend/app/providers/gemini_provider.py`. This review was performed without modifying source code and without making Gemini API calls.

## 1. SDK Client Initialization

The provider imports:

```python
from google import genai
from google.genai import types
```

During `GeminiProvider.__init__`, it loads the prompt and initializes exactly one client instance:

```python
self.client = genai.Client(api_key=settings.GEMINI_API_KEY)
```

The client is stored on the provider and reused for subsequent requests. A new client is not created inside `answer()` or `readiness()`.

The installed local SDK is `google-genai 2.22.0`. With no explicit HTTP options supplied, the inspected SDK client defaults were:

- Base URL: `https://generativelanguage.googleapis.com/`
- API version: `v1beta`

The provider itself does not explicitly configure either value.

## 2. Exact Model Invocation

The provider invokes the synchronous SDK method through a worker thread:

```python
response = await asyncio.to_thread(
    self.client.models.generate_content,
    model=self.settings.GEMINI_MODEL_ID,
    contents=self._build_contents(request),
    config=config,
)
```

The configuration object is built as:

```python
config = types.GenerateContentConfig(
    system_instruction=self.system_prompt,
    temperature=self.settings.GEMINI_TEMPERATURE,
    max_output_tokens=self.settings.GEMINI_MAX_TOKENS,
    tools=[types.Tool(file_search=types.FileSearch(
        file_search_store_names=[self.settings.GEMINI_FILE_SEARCH_STORE]
    ))],
)
```

The current provider requires a configured File Search store before invoking the model. If the store is absent, it returns a configuration error and does not call `generate_content`.

## 3. SDK APIs Used

### `client.models.generate_content`

Yes. This is the only model-generation API invoked by the provider.

### `client.chats`

No. The provider does not create or use a chat session.

### `client.interactions`

No. The provider does not use the Interactions API.

### File Search tools

Yes. It uses the installed SDK's typed File Search tool:

```python
types.Tool(
    file_search=types.FileSearch(
        file_search_store_names=[self.settings.GEMINI_FILE_SEARCH_STORE]
    )
)
```

### File Search store API

Readiness uses:

```python
await asyncio.to_thread(
    self.client.file_search_stores.get,
    name=self.settings.GEMINI_FILE_SEARCH_STORE,
)
```

The provider does not create, upload, list, or delete stores.

## 4. Exact Request Payload Shape

The SDK receives these keyword arguments:

```python
{
    "model": settings.GEMINI_MODEL_ID,
    "contents": self._build_contents(request),
    "config": types.GenerateContentConfig(
        system_instruction=self.system_prompt,
        temperature=settings.GEMINI_TEMPERATURE,
        max_output_tokens=settings.GEMINI_MAX_TOKENS,
        tools=[
            types.Tool(
                file_search=types.FileSearch(
                    file_search_store_names=[settings.GEMINI_FILE_SEARCH_STORE]
                )
            )
        ],
    ),
}
```

`_build_contents()` produces Gemini content dictionaries in this shape:

```python
{
    "role": "user" or "model",
    "parts": [{"text": "..."}],
}
```

Valid prior `user` entries become `role="user"`; valid prior `assistant` entries become `role="model"`. The current visitor message is appended as one final `user` content entry. A matching final user history entry is removed first to avoid duplication. History is limited to `MAX_CONTEXT_MESSAGES` after filtering.

## 5. Exact File Search Integration

The grounding tool is attached through `GenerateContentConfig.tools`:

```python
tools=[types.Tool(file_search=types.FileSearch(
    file_search_store_names=[self.settings.GEMINI_FILE_SEARCH_STORE]
))]
```

The configured store value is passed unchanged as the single element of `file_search_store_names`.

The provider does not put the store identifier in visitor-facing text or provider metadata. It also does not manually construct a File Search endpoint.

## 6. SDK Methods Actually Invoked

At runtime, the provider invokes these SDK methods:

1. `genai.Client(...)` during initialization.
2. `self.client.models.generate_content(...)` during `answer()` when a store is configured.
3. `self.client.file_search_stores.get(...)` during `readiness()` when a store is configured.

The provider does not invoke:

- `self.client.models.list()`
- `self.client.chats...`
- `self.client.interactions...`
- File Search store creation or upload methods
- Any manually built HTTP request

## 7. Hardcoded API Version

There is no API version hardcoded in `gemini_provider.py`.

The locally inspected `google-genai 2.22.0` client defaulted to `v1beta` because the provider calls `genai.Client(api_key=...)` without `http_options`. That default belongs to the SDK configuration, not provider code.

## 8. Manually Constructed `generateContent` Endpoints

There are none.

The provider calls the SDK method `client.models.generate_content`; it does not construct a URL containing `generateContent`, `models/`, `v1`, or `v1beta`.

## 9. Why Generation Could Return HTTP 404 While `models.list()` Succeeds

The provider does not currently call `models.list()`, but those two operations can have different requirements and endpoint behavior. A successful model-list request proves only that the API key can reach and use the model-discovery endpoint. It does not prove that the specific generation request is valid or available.

Possible causes include:

- **Invalid or unavailable model identifier:** `settings.GEMINI_MODEL_ID` is passed directly to `generate_content`. A typo, retired model, model available only in another API surface, or a model name not valid for the selected API version can produce a generation 404 while listing models still works.
- **Resource-name/API-surface mismatch:** The SDK supports different model formats for the Gemini Developer API and Vertex AI. A full Vertex-style resource name, publisher path, or other identifier can be incompatible with the current client mode even though model discovery succeeds.
- **API-version mismatch:** The inspected SDK defaults to `v1beta`. A model or File Search capability may not be available at the version selected by the SDK, while the list endpoint remains available. Conversely, manually configured client options outside this provider could select a version where the requested operation or tool is absent.
- **File Search store/resource mismatch:** The model request includes `file_search_store_names=[settings.GEMINI_FILE_SEARCH_STORE]`. A missing, deleted, malformed, wrong-project, or wrong-location store can make the grounded generation request fail even if model listing succeeds. This is a distinct resource lookup from model discovery.
- **Feature or model compatibility:** A model may be listable but not support the requested File Search tool or the particular `generate_content` configuration. Model discovery does not validate this exact combination of model, tool, store, and request shape.
- **Project, location, or account context differences:** Model listing and generation can resolve against different backend resource contexts depending on client mode, API key project, Vertex settings, model resource form, or store ownership. A model-list response alone does not establish access to the requested grounded-generation resource.
- **Endpoint/API family mismatch outside this file:** This provider uses the SDK's default Gemini Developer API client. If surrounding deployment configuration changes the SDK client mode or HTTP options, generation and listing may target different API families or resource namespaces.

The most direct diagnostic checks, without exposing secrets, are to log or inspect only the sanitized model identifier category and configured API mode, verify the exact model name against the SDK's supported model representation, verify the File Search store belongs to the same project/context, and confirm that the selected model supports File Search. Raw provider errors, API keys, store identifiers, and retrieved content should not be sent to visitors.
