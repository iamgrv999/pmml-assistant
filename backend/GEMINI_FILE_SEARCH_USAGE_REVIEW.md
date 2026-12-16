# Gemini File Search Usage Review

Scope: installed backend virtual environment and `backend/app/providers/gemini_provider.py`. No source files were modified and no Gemini API calls were made.

## Installed SDK

The backend virtual environment contains:

```text
google-genai 2.22.0
```

A local `genai.Client(api_key=...)` inspection showed these defaults:

```text
base_url = https://generativelanguage.googleapis.com/
api_version = v1beta
```

The API key used for inspection was a redacted placeholder; no project credentials were read or sent.

## 1. Is File Search Supported With `client.models.generate_content()`?

Yes, in the installed SDK surface.

Evidence from the local package:

- `types.Tool` has a `file_search` field.
- `types.FileSearch` has `file_search_store_names`, `top_k`, and `metadata_filter` fields.
- `types.GenerateContentConfig` has a `tools` field.
- The local `types.FileSearch` docstring says: `The FileSearch tool that retrieves knowledge from Semantic Retrieval corpora.`
- The same docstring says the type is not supported in Vertex AI.

Therefore the installed SDK models File Search as a tool supplied through `GenerateContentConfig.tools` to `models.generate_content()` for the Gemini Developer API path.

This conclusion is based on the installed SDK's actual types and implementation, not on an unverified method name.

## 2. Is File Search Expected Through Interactions or Another API?

For this installed SDK and the current Developer API client configuration:

- File Search is available as a `types.Tool(file_search=types.FileSearch(...))` passed to `client.models.generate_content()`.
- `client.interactions.create(...)` exists in SDK version 2.22.0, but the current provider does not use it, and local SDK inspection did not indicate that it is required for this File Search tool shape.
- `client.chats` is not used by the provider.
- `client.file_search_stores.get(...)` is a store-management/readiness API, not the generation API.

The installed SDK therefore supports the current high-level workflow:

```text
client.file_search_stores.get(...)       # store availability/readiness
client.models.generate_content(...,
    config=GenerateContentConfig(tools=[Tool(file_search=FileSearch(...))]))
```

No alternate request shape was required by the installed SDK types inspected here.

## 3. Exact SDK Signatures

The signatures below were obtained locally with `inspect.signature()` from the backend virtual environment.

### `models.generate_content`

```python
client.models.generate_content(
    *,
    model: str,
    contents: ContentListUnionDict,
    config: GenerateContentConfigOrDict | None = None,
) -> GenerateContentResponse
```

The exact printed SDK signature is effectively:

```text
(*, model: str, contents: Union[...], config: Union[google.genai.types.GenerateContentConfig, google.genai.types.GenerateContentConfigDict, NoneType] = None) -> google.genai.types.GenerateContentResponse
```

### `interactions.create`

```python
client.interactions.create(
    *,
    request: Any = None,
    api_version: str | None = None,
    extra_headers: Mapping[str, str] | None = None,
    extra_query: Mapping[str, Any] | None = None,
    extra_body: Mapping[str, Any] | None = None,
    timeout: float | httpx.Timeout | None = None,
    **body: Any,
) -> Interaction | Stream[InteractionSSEEvent]
```

### `file_search_stores.create`

```python
client.file_search_stores.create(
    *,
    config: CreateFileSearchStoreConfig | CreateFileSearchStoreConfigDict | None = None,
) -> FileSearchStore
```

### `file_search_stores.get`

```python
client.file_search_stores.get(
    *,
    name: str,
    config: GetFileSearchStoreConfig | GetFileSearchStoreConfigDict | None = None,
) -> FileSearchStore
```

Relevant local type fields were also inspected:

```python
Tool.__annotations__["file_search"]
FileSearch.__annotations__
# {
#   "file_search_store_names": Optional[list[str]],
#   "top_k": Optional[int],
#   "metadata_filter": Optional[str],
# }

GenerateContentConfig.__annotations__["tools"]
```

## 4. Does the Current Provider Match the SDK File Search Workflow?

Yes for the installed SDK's Gemini Developer API path.

Current provider code:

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

It then invokes:

```python
response = await asyncio.to_thread(
    self.client.models.generate_content,
    model=self.settings.GEMINI_MODEL_ID,
    contents=self._build_contents(request),
    config=config,
)
```

That matches the installed SDK's exposed File Search tool structure:

```python
GenerateContentConfig(
    tools=[
        Tool(
            file_search=FileSearch(
                file_search_store_names=[store_name]
            )
        )
    ]
)
```

The provider also correctly uses `file_search_stores.get(name=...)` for readiness, which is a separate store API.

Important limitation from the installed SDK evidence: `types.FileSearch` is documented locally as not supported in Vertex AI. The provider initializes `genai.Client(api_key=...)`, so it is using the Gemini Developer API mode rather than Vertex AI mode unless external code changes client configuration.

## 5. Why Can `file_search_stores.get` Succeed While `generate_content` Returns HTTP 404?

The two calls validate different resources and use different backend routes.

### Different operations

`file_search_stores.get(name=...)` verifies that the File Search store resource can be retrieved. It does not validate the selected generation model, generation route, or the combination of model plus File Search tool.

`models.generate_content(model=...)` performs a POST generation request to a model-specific route. The local SDK implementation constructs the path as:

```python
path = "{model}:generateContent".format_map(request_url_dict)
```

For the non-Vertex path, the SDK then sends that path through its API client using the default base URL and API version. In the inspected environment those defaults were:

```text
https://generativelanguage.googleapis.com/
v1beta
```

By contrast, model listing uses a GET route represented internally as `{models_url}`. A successful listing response does not prove that the model-specific generation route exists or accepts the supplied model identifier.

### Evidence-based causes of a 404

Without making the failing API call, the exact runtime cause cannot be established. The local SDK evidence supports these distinct possibilities:

1. **The model identifier is not valid for generation.** `settings.GEMINI_MODEL_ID` is passed directly as `model`. A typo, retired model, wrong name prefix, or a model that is listable but unavailable to this generation route can produce 404.
2. **API version mismatch.** The installed SDK defaults to `v1beta`. A model or File Search capability may be exposed differently across API versions. Store retrieval can succeed while the generation route for that model or tool is absent at the selected version.
3. **API-family or client-mode mismatch.** The SDK has different model-name handling for the Gemini Developer API and Vertex AI. A Developer API key client using a Vertex-style model/resource name, or a Vertex-only model on the Developer API route, can fail generation even though discovery succeeds.
4. **File Search tool compatibility.** The local SDK exposes File Search for `models.generate_content`, but its type docstring explicitly says File Search is not supported in Vertex AI. If the actual runtime client is configured for Vertex AI elsewhere, the tool/request combination can fail independently of store retrieval.
5. **Store/model/project context mismatch.** `file_search_stores.get` confirms the store is retrievable in its resource context. It does not prove the selected model can use that store, that the store belongs to the same API-key project, or that the store name is valid for the generation request.
6. **Generation route availability.** Model discovery and generation can have different rollout, region, entitlement, or feature availability. A model may appear in discovery while its `generateContent` operation is unavailable for the current account or API surface.

A 404 from generation is therefore not contradicted by a successful store GET or model listing. Those successes establish reachability and permissions for their own operations only.

## 6. Smallest Possible Code Change

Based on the installed SDK inspection, no API migration is justified solely from the current provider code: its File Search request shape matches the SDK's local types.

The smallest diagnostic code change would be to make the client/API mode explicit and verify the exact model resource used by generation, while retaining the existing `models.generate_content(..., config=GenerateContentConfig(tools=[Tool(file_search=FileSearch(...))]))` call.

Concretely, the minimal likely fix depends on the failing 404 cause:

- If the configured model ID is wrong or retired, change only `GEMINI_MODEL_ID` to an available Developer API model identifier.
- If the deployment is actually Vertex AI, change client initialization to the intended Vertex configuration and use a Vertex-supported grounding workflow; the installed File Search type explicitly says it is not supported there, so this is not a one-line tool rename.
- If the store and model are from different API/project contexts, correct the configured store/model resources rather than changing the request shape.
- If an explicit API version is required by the deployment, pass SDK-supported `HttpOptions(api_version=...)` at client construction, but only after confirming the target API version and feature availability.

The smallest source-level change cannot be selected from local inspection alone because no live failure response was examined and no API call was made. The current provider already uses the installed SDK's File Search workflow; the next safe diagnostic is to validate the configured model identifier and client mode against the same API surface as the File Search store.
