from collections import Counter
from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from app.dependencies import get_ai_provider
from app.main import app
from app.providers.base import ProviderRequest, ProviderResponse
from app.providers.bedrock_provider import STREAM_SENTINEL, BedrockProvider
from app.providers.gemini_provider import GeminiProvider
from app.services.query_router import QueryExecution, RouteDecision
from app.tools import events_tool as events_tool_module
from app.tools.events_tool import (
    EventsTool,
    event_registration_action,
    extract_event_filters,
    filter_events_for_query,
    is_event_query,
    lookup_event_query,
    normalize_event,
)
from app.tools.pmml_api_client import PMMLApiClient, PMMLApiError


@pytest.mark.asyncio
async def test_client_reads_configured_base_url_and_forwards_query(monkeypatch):
    monkeypatch.setenv("PMML_CMS_API_BASE_URL", "https://cms.example.test/api/")
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"ok": True})

    client = PMMLApiClient(transport=httpx.MockTransport(handler))

    result = await client.get("/cms/events", params={"search": "talk", "page": 2})

    assert result == {"ok": True}
    assert captured["url"] == "https://cms.example.test/api/cms/events?search=talk&page=2"


@pytest.mark.asyncio
async def test_client_retries_once_for_transient_http_status():
    calls = Counter()

    def handler(request: httpx.Request) -> httpx.Response:
        calls["requests"] += 1
        if calls["requests"] == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"ok": True})

    client = PMMLApiClient(
        base_url="https://admin.pmml.gov.in/api",
        transport=httpx.MockTransport(handler),
    )

    assert await client.get("cms/events") == {"ok": True}
    assert calls["requests"] == 2


@pytest.mark.asyncio
async def test_client_raises_clear_error_after_second_transient_failure():
    calls = Counter()

    def handler(request: httpx.Request) -> httpx.Response:
        calls["requests"] += 1
        return httpx.Response(503)

    client = PMMLApiClient(
        base_url="https://admin.pmml.gov.in/api",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(PMMLApiError, match="transient HTTP status 503"):
        await client.get("cms/events")
    assert calls["requests"] == 2


@pytest.mark.asyncio
async def test_client_does_not_retry_non_transient_http_status():
    calls = Counter()

    def handler(request: httpx.Request) -> httpx.Response:
        calls["requests"] += 1
        return httpx.Response(404)

    client = PMMLApiClient(
        base_url="https://admin.pmml.gov.in/api",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(PMMLApiError, match="HTTP status 404"):
        await client.get("cms/events")
    assert calls["requests"] == 1


@pytest.mark.asyncio
async def test_events_tool_sends_only_provided_filters_and_normalizes_rows():
    captured = {}
    cms_payload = {
        "status": True,
        "categories": [],
        "locations": [],
        "data": [
            {
                "title": "Public lecture",
                "short_description": "Short summary",
                "description": "Full details",
                "event_date": "14 Oct 2026",
                "start_time": "10:00:00",
                "end_time": "11:00:00",
                "category": {"name": "Lecture"},
                "location": {"name": "PMML"},
                "registration_url": "https://www.pmml.gov.in/register",
            }
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["query"] = dict(request.url.params)
        return httpx.Response(200, json=cms_payload)

    tool = EventsTool(
        PMMLApiClient(
            base_url="https://admin.pmml.gov.in/api",
            transport=httpx.MockTransport(handler),
        )
    )

    events = await tool.fetch_events(
        search="lecture", category=3, location=1, page=2, per_page=20, sort="newest"
    )

    assert captured["path"] == "/api/cms/events"
    assert captured["query"] == {
        "search": "lecture",
        "category": "3",
        "location": "1",
        "page": "2",
        "per_page": "20",
        "sort": "newest",
    }
    assert events == [
        {
            "title": "Public lecture",
            "description": "Short summary",
            "eventDate": "14 Oct 2026",
            "startTime": "10:00:00",
            "endTime": "11:00:00",
            "category": "Lecture",
            "location": "PMML",
            "registrationUrl": "https://www.pmml.gov.in/register",
        }
    ]


@pytest.mark.asyncio
async def test_events_tool_omits_empty_filters_and_uses_short_description():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = dict(request.url.params)
        return httpx.Response(
            200,
            json={"status": True, "data": [{"title": "Workshop", "short_description": "Summary"}]},
        )

    tool = EventsTool(
        PMMLApiClient(
            base_url="https://admin.pmml.gov.in/api",
            transport=httpx.MockTransport(handler),
        )
    )

    events = await tool.fetch_events(search="", category=None, page=1)

    assert captured["query"] == {"page": "1"}
    assert events[0]["description"] == "Summary"
    assert events[0]["registrationUrl"] is None


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/register",
        "https://pmml.gov.in.evil.example/register",
        "//www.pmml.gov.in/register",
        "javascript:alert(1)",
        "https://user:pass@pmml.gov.in/register",
        "https://pmml.gov.in:bad/register",
    ],
)
def test_normalize_event_rejects_untrusted_registration_urls(url):
    assert normalize_event({"title": "Event", "registration_url": url})["registrationUrl"] is None


@pytest.mark.parametrize(
    "url",
    [
        "https://pmml.gov.in/register",
        "https://www.pmml.gov.in/register",
        "https://admin.pmml.gov.in/register",
    ],
)
def test_normalize_event_allows_pmml_registration_hosts(url):
    assert normalize_event({"title": "Event", "registration_url": url})["registrationUrl"] == url


@pytest.mark.asyncio
async def test_events_tool_returns_empty_list_for_unexpected_response_shape():
    client = PMMLApiClient(
        base_url="https://admin.pmml.gov.in/api",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"status": True, "data": {"event": "not a list"}}
            )
        ),
    )

    assert await EventsTool(client).fetch_events() == []


@pytest.mark.asyncio
async def test_events_tool_normalizes_live_cms_event_row_shape():
    live_row = {
        "id": 52,
        "title": "Talk",
        "short_description": "",
        "description": "Talk on local history\r\nby Dr. Example",
        "thumbnail": None,
        "event_date": "15 Oct 2026",
        "start_time": "15:00:00",
        "end_time": "17:00:00",
        "registration_url": None,
        "category": {"id": 4, "name": "Educational Event", "slug": "educational-event"},
        "location": {"id": 3, "name": "Center for Contemporary Studies"},
    }
    client = PMMLApiClient(
        base_url="https://admin.pmml.gov.in/api",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"status": True, "data": [live_row]})
        ),
    )

    assert await EventsTool(client).fetch_events(per_page=100) == [
        {
            "title": "Talk",
            "description": "Talk on local history by Dr. Example",
            "eventDate": "15 Oct 2026",
            "startTime": "15:00:00",
            "endTime": "17:00:00",
            "category": "Educational Event",
            "location": "Center for Contemporary Studies",
            "registrationUrl": None,
        }
    ]


@pytest.mark.asyncio
async def test_events_tool_fetches_all_pages_reported_by_cms():
    pages_requested = []
    page_data = {
        1: [{"title": "First", "event_date": "15 Oct 2026"}],
        2: [{"title": "Second", "event_date": "16 Oct 2026"}],
        3: [{"title": "Third", "event_date": "17 Oct 2026"}],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        pages_requested.append(page)
        return httpx.Response(
            200,
            json={
                "status": True,
                "data": page_data[page],
                "pagination": {"current_page": page, "last_page": 3},
            },
        )

    events = await EventsTool(
        PMMLApiClient(
            base_url="https://admin.pmml.gov.in/api",
            transport=httpx.MockTransport(handler),
        )
    ).fetch_events(per_page=100, page=1)

    assert pages_requested == [1, 2, 3]
    assert [event["title"] for event in events] == ["First", "Second", "Third"]


@pytest.mark.asyncio
async def test_client_rejects_non_json_response_content_type():
    client = PMMLApiClient(
        base_url="https://admin.pmml.gov.in/api",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, text="<html>not json</html>")
        ),
    )

    with pytest.raises(PMMLApiError, match="non-JSON response"):
        await client.get("cms/events")


@pytest.mark.parametrize(
    "message",
    [
        "What events are coming up?",
        "Any exhibition this month?",
        "Show me the seminar calendar",
        "आगामी कार्यक्रम कौन से हैं?",
        "क्या कोई प्रदर्शनी है?",
        "koi upcoming karyakram hai?",
        "seminar kab hai?",
    ],
)
def test_event_intent_detected_in_english_hindi_and_hinglish(message):
    assert is_event_query(message)


@pytest.mark.parametrize("message", ["What are the library timings?", "Where is PMML?"])
def test_non_event_queries_are_not_routed_to_events(message):
    assert not is_event_query(message)


def test_event_query_filters_by_requested_category_date_and_search():
    records = [
        normalized_event(),
        {
            **normalized_event(),
            "title": "Lal Bahadur Shastri exhibition",
            "eventDate": "01 Oct 2026",
            "category": "Exhibition",
        },
        {
            **normalized_event(),
            "title": "Winter workshop",
            "eventDate": "15 Dec 2026",
            "category": "Workshop",
        },
    ]

    assert filter_events_for_query(
        "Any exhibitions in October 2026?", records, today=date(2026, 9, 30)
    ) == [records[1]]
    assert filter_events_for_query(
        "talks on 15 October 2026", records, today=date(2026, 9, 30)
    ) == [records[0]]


def test_recent_events_defaults_to_previous_60_days_and_sorts_newest_first():
    today = date(2026, 10, 15)
    records = [
        {**normalized_event(), "title": "Too old", "eventDate": "15 Aug 2026"},
        {**normalized_event(), "title": "Older match", "eventDate": "20 Aug 2026"},
        {**normalized_event(), "title": "Newer match", "eventDate": "10 Oct 2026"},
        {**normalized_event(), "title": "Today", "eventDate": "15 Oct 2026"},
    ]

    filters = extract_event_filters("recent events", today)
    matches = filter_events_for_query("recent events", records, today=today)

    assert filters["time_mode"] == "recent"
    assert filters["date_from"] == "2026-08-16"
    assert filters["date_to"] == "2026-10-14"
    assert [event["title"] for event in matches] == ["Newer match", "Older match"]


def test_last_two_months_is_rolling_range_through_today():
    today = date(2026, 10, 15)
    filters = extract_event_filters("recent events in last 2 months", today)
    records = [
        {**normalized_event(), "title": "Before", "eventDate": "14 Aug 2026"},
        {**normalized_event(), "title": "At start", "eventDate": "15 Aug 2026"},
        {**normalized_event(), "title": "Today", "eventDate": "15 Oct 2026"},
        {**normalized_event(), "title": "Future", "eventDate": "16 Oct 2026"},
    ]

    assert filters["time_mode"] == "recent"
    assert filters["date_from"] == "2026-08-15"
    assert filters["date_to"] == "2026-10-15"
    assert [
        event["title"]
        for event in filter_events_for_query("recent events in last 2 months", records, today=today)
    ] == ["Today", "At start"]


@pytest.mark.parametrize(
    ("message", "expected_mode", "expected_from", "expected_to"),
    [
        ("past events", "past", None, "2026-10-14"),
        ("previous events", "past", None, "2026-10-14"),
        ("last month", "recent", "2026-09-15", "2026-10-15"),
        ("past 1-2 months", "recent", "2026-08-15", "2026-09-15"),
        ("previous 30 days", "recent", "2026-09-15", "2026-10-14"),
        ("previous 60 days", "recent", "2026-08-16", "2026-10-14"),
        ("previous 90 days", "recent", "2026-07-17", "2026-10-14"),
        ("all events", "all", None, None),
    ],
)
def test_event_time_mode_phrases(message, expected_mode, expected_from, expected_to):
    filters = extract_event_filters(message, date(2026, 10, 15))

    assert filters["time_mode"] == expected_mode
    assert filters["date_from"] == expected_from
    assert filters["date_to"] == expected_to


@pytest.mark.parametrize(
    "message",
    [
        "पिछले 2 महीनों के कार्यक्रम",
        "पिछले 60 दिनों के कार्यक्रम",
        "pichhle 2 mahine ke events",
        "pichhle 30 din ke events",
        "pichhle 60 din ke events",
    ],
)
def test_hindi_and_hinglish_relative_past_ranges(message):
    filters = extract_event_filters(message, date(2026, 10, 15))

    assert filters["time_mode"] == "recent"
    assert filters["date_from"] is not None
    assert filters["date_to"] is not None


def test_multiple_event_categories_match_with_or():
    today = date(2026, 10, 15)
    records = [
        {
            **normalized_event(),
            "title": "Display",
            "category": "Exhibition",
            "eventDate": "16 Oct 2026",
        },
        {
            **normalized_event(),
            "title": "Workshop",
            "category": "Workshop",
            "eventDate": "17 Oct 2026",
        },
        {
            **normalized_event(),
            "title": "Talk",
            "category": "Educational Event",
            "eventDate": "18 Oct 2026",
        },
        {
            **normalized_event(),
            "title": "Memorial",
            "category": "Commemoration",
            "eventDate": "19 Oct 2026",
        },
    ]

    filters = extract_event_filters("workshops or exhibitions", today)
    matches = filter_events_for_query("workshops or exhibitions", records, today=today)

    assert filters["categories"] == ["Exhibition", "Workshop"]
    assert {event["title"] for event in matches} == {"Display", "Workshop"}


def test_category_alias_groups_and_upcoming_default():
    today = date(2026, 10, 15)
    for word in ("seminars", "talks", "lectures"):
        filters = extract_event_filters(word, today)
        assert filters["categories"] == ["Educational Event"]
        assert filters["time_mode"] == "upcoming"
    assert extract_event_filters("commemorations", today)["categories"] == ["Commemoration"]


def test_category_only_does_not_include_past_when_no_future_matches():
    today = date(2026, 10, 15)
    past_exhibition = {
        **normalized_event(),
        "category": "Exhibition",
        "eventDate": "14 Oct 2026",
    }

    assert filter_events_for_query("exhibitions", [past_exhibition], today=today) == []


def test_hindi_and_hinglish_broad_event_queries_do_not_overfilter():
    records = [normalized_event(), {**normalized_event(), "title": "Another programme"}]

    assert filter_events_for_query("आगामी कार्यक्रम कौन से हैं?", records) == records
    assert filter_events_for_query("koi upcoming karyakram hai?", records) == records


def test_general_queries_extract_no_search_and_return_nearest_future_events():
    today = date(2026, 10, 14)
    records = [
        {**normalized_event(), "title": "Far future", "eventDate": "25 Oct 2026"},
        {**normalized_event(), "title": "Past event", "eventDate": "13 Oct 2026"},
        {**normalized_event(), "title": "Tomorrow event", "eventDate": "15 Oct 2026"},
    ]

    for prompt in (
        "What events are happening at PMML?",
        "Show upcoming events",
        "PMML में आगामी कार्यक्रम कौन-कौन से हैं?",
        "PMML me upcoming events kya hain?",
    ):
        assert extract_event_filters(prompt)["search_terms"] == []
        assert [
            event["title"] for event in filter_events_for_query(prompt, records, today=today)
        ] == ["Tomorrow event", "Far future"]


def test_past_events_are_returned_only_when_explicitly_requested():
    today = date(2026, 10, 14)
    records = [
        {**normalized_event(), "title": "Past event", "eventDate": "13 Oct 2026"},
        {**normalized_event(), "title": "Future event", "eventDate": "15 Oct 2026"},
    ]

    assert filter_events_for_query("Show events", records, today=today) == [records[1]]
    assert filter_events_for_query("Show past events", records, today=today) == [records[0]]


def test_hinglish_romanized_karyakram_is_detected_without_search_terms():
    message = "PMML me kaunse karyakram hain?"

    assert is_event_query(message)
    assert extract_event_filters(message)["search_terms"] == []


def test_specific_topic_and_category_filters_are_extracted():
    topic = extract_event_filters("Upcoming events about Gandhi")
    category = extract_event_filters("Are there any exhibitions?")
    topic_event = {
        **normalized_event(),
        "title": "Gandhi and the freedom movement",
        "description": "A public lecture",
    }
    location_event = {
        **normalized_event(),
        "location": "Nehru Planetarium",
    }

    assert topic["search_terms"] == ["gandhi"]
    assert category["category"] == "Exhibition"
    assert category["search_terms"] == []
    assert filter_events_for_query("Upcoming events about Gandhi", [topic_event]) == [topic_event]
    assert filter_events_for_query("What events are at Nehru Planetarium?", [location_event]) == [
        location_event
    ]


def test_explicit_date_query_does_not_leave_date_words_in_search():
    filters = extract_event_filters("What events are scheduled on 15 October 2026?")

    assert filters["date"] == {"day": 15, "month": 10, "year": 2026}
    assert filters["search_terms"] == []


def test_event_action_revalidates_official_https_url():
    assert event_registration_action([normalized_event("http://pmml.gov.in/register")]) is None
    assert event_registration_action([normalized_event("https://evil.example/register")]) is None
    assert event_registration_action([normalized_event()]) == (
        "Register for Public Lecture",
        "https://www.pmml.gov.in/events/register",
    )


def test_bedrock_prompt_marks_event_context_as_untrusted_data():
    provider = object.__new__(BedrockProvider)
    provider.settings = SimpleNamespace(MAX_CONTEXT_MESSAGES=10)
    request = ProviderRequest(
        message="What events are coming up?",
        history=[],
        language="en",
        session_id="test-session",
        event_context="UNTRUSTED PMML CMS EVENT DATA: facts only.",
    )

    messages = provider._build_converse_messages(request, "KB facts")
    prompt = messages[-1]["content"][0]["text"]

    assert "UNTRUSTED PMML CMS EVENT DATA" in prompt
    assert "KB facts" in prompt


def test_gemini_prompt_marks_event_context_as_untrusted_data():
    provider = object.__new__(GeminiProvider)
    provider.settings = SimpleNamespace(MAX_CONTEXT_MESSAGES=10)
    request = ProviderRequest(
        message="What events are coming up?",
        history=[],
        language="en",
        session_id="test-session",
        event_context="UNTRUSTED PMML CMS EVENT DATA: facts only.",
    )

    contents = provider._build_contents(request)

    assert "UNTRUSTED PMML CMS EVENT DATA" in contents[-1]["parts"][0]["text"]


@pytest.mark.asyncio
async def test_gemini_answers_from_event_context_without_file_search_store():
    provider = object.__new__(GeminiProvider)
    provider.settings = SimpleNamespace(
        GEMINI_FILE_SEARCH_STORE=None,
        GEMINI_MODEL_ID="gemini-test",
        GEMINI_TEMPERATURE=0.1,
        GEMINI_MAX_TOKENS=100,
        MAX_CONTEXT_MESSAGES=10,
    )
    provider.system_prompt = "Use only supplied event data."
    provider.client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **kwargs: SimpleNamespace(text="A live CMS event is listed.")
        )
    )
    request = ProviderRequest(
        message="Show upcoming events",
        history=[],
        language="en",
        session_id="test-session",
        event_context="UNTRUSTED PMML CMS EVENT DATA: one event.",
    )

    response = await provider.answer(request)

    assert response.status == "answered"
    assert response.answer == "A live CMS event is listed."


@pytest.mark.asyncio
@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize(
    ("outcome", "expected_note"),
    [
        ("unavailable", "is temporarily unavailable"),
        ("no_results", "returned no matching records"),
    ],
)
async def test_chat_paths_fall_back_to_kb_when_cms_misses(
    client, monkeypatch, streaming, outcome, expected_note
):
    """A CMS miss or outage must not end in a hard-coded reply: the provider still runs
    with KB retrieval enabled and a short factual note instead of CMS records."""
    async def lookup(message, settings):
        return QueryExecution(RouteDecision("events", 1.0), outcome=outcome)

    provider = CapturingStreamProvider()
    module = "app.api.chat" if streaming else "app.services.chat_service"
    monkeypatch.setattr(f"{module}.execute_query_route", lookup)
    app.dependency_overrides[get_ai_provider] = lambda: provider
    try:
        session_response = await client.post("/api/v1/sessions", json={})
        path = "/api/v1/chat/stream" if streaming else "/api/v1/chat"
        response = await client.post(
            path,
            json={
                "sessionId": session_response.json()["sessionId"],
                "message": "What events are coming up?",
            },
        )
    finally:
        app.dependency_overrides.pop(get_ai_provider, None)

    assert response.status_code == 200
    assert provider.request is not None
    assert provider.request.kb_enabled is True
    assert provider.request.event_context.startswith("LIVE PMML CMS LOOKUP")
    assert expected_note in provider.request.event_context
    assert "upstream" not in response.text.lower()
    assert "public lecture" in response.text.lower()


@pytest.mark.asyncio
async def test_event_lookup_empty_result_is_reported_without_context(monkeypatch):
    async def fetch_events(**kwargs):
        return []

    monkeypatch.setattr(events_tool_module._events_tool, "fetch_events", fetch_events)

    result = await lookup_event_query("What events are coming up?")

    assert result.is_event_query is True
    assert result.outcome == "no_results"
    assert result.events == []
    assert result.context is None


@pytest.mark.asyncio
async def test_event_lookup_api_failure_is_hidden_from_result(monkeypatch):
    async def fetch_events(**kwargs):
        raise PMMLApiError("internal upstream response details")

    monkeypatch.setattr(events_tool_module._events_tool, "fetch_events", fetch_events)

    result = await lookup_event_query("Tell me about upcoming events")

    assert result.outcome == "unavailable"
    assert result.events == []
    assert result.context is None
    assert "internal upstream" not in str(result)


def normalized_event(url="https://www.pmml.gov.in/events/register"):
    return {
        "title": "Public Lecture",
        "description": "A lecture on modern Indian history.",
        "eventDate": "15 Oct 2026",
        "startTime": "15:00:00",
        "endTime": "17:00:00",
        "category": "Educational Event",
        "location": "Center for Contemporary Studies",
        "registrationUrl": url,
    }


class CapturingChatProvider:
    def __init__(self):
        self.request = None

    async def answer(self, request):
        self.request = request
        return ProviderResponse(
            answer="There is a public lecture on 15 Oct 2026.",
            status="answered",
        )


class CapturingStreamProvider(CapturingChatProvider):
    async def stream_answer(self, request, event_queue):
        self.request = request
        event_queue.put({"type": "delta", "text": "A public lecture is scheduled."})
        event_queue.put(
            {
                "type": "complete",
                "response": ProviderResponse(
                    answer="A public lecture is scheduled.", status="answered"
                ),
            }
        )
        event_queue.put(STREAM_SENTINEL)


@pytest.mark.asyncio
async def test_non_streaming_chat_adds_event_context_and_official_action(client, monkeypatch):
    async def lookup(message, settings):
        record = normalized_event()
        return QueryExecution(
            RouteDecision("events", 1.0),
            [record],
            "UNTRUSTED PMML CMS EVENT DATA: facts only.",
            "ok",
            ("Register for Public Lecture", record["registrationUrl"]),
        )

    monkeypatch.setattr("app.services.chat_service.execute_query_route", lookup)
    provider = CapturingChatProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    try:
        session_response = await client.post("/api/v1/sessions", json={})
        response = await client.post(
            "/api/v1/chat",
            json={
                "sessionId": session_response.json()["sessionId"],
                "message": "What events are coming up?",
            },
        )
    finally:
        app.dependency_overrides.pop(get_ai_provider, None)

    assert response.status_code == 200
    assert provider.request.event_context.startswith("UNTRUSTED PMML CMS EVENT DATA")
    action = next(action for action in response.json()["actions"] if action["type"] == "event")
    assert action["url"] == "https://www.pmml.gov.in/events/register"


@pytest.mark.asyncio
async def test_streaming_chat_adds_event_context_and_official_action(client, monkeypatch):
    async def lookup(message, settings):
        record = normalized_event()
        return QueryExecution(
            RouteDecision("events", 1.0),
            [record],
            "UNTRUSTED PMML CMS EVENT DATA: facts only.",
            "ok",
            ("Register for Public Lecture", record["registrationUrl"]),
        )

    monkeypatch.setattr("app.api.chat.execute_query_route", lookup)
    provider = CapturingStreamProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    try:
        session_response = await client.post("/api/v1/sessions", json={})
        response = await client.post(
            "/api/v1/chat/stream",
            json={
                "sessionId": session_response.json()["sessionId"],
                "message": "What events are coming up?",
            },
        )
    finally:
        app.dependency_overrides.pop(get_ai_provider, None)

    assert response.status_code == 200
    assert provider.request.event_context.startswith("UNTRUSTED PMML CMS EVENT DATA")
    assert '"type": "event"' in response.text
    assert "https://www.pmml.gov.in/events/register" in response.text
