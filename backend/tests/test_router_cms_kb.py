"""Haiku router parsing, minimal rules, CMS endpoint coverage and CMS + KB combination."""

import json
from types import SimpleNamespace

import httpx
import pytest

from app.config import Settings
from app.providers.base import ProviderRequest
from app.providers.bedrock_provider import BedrockProvider
from app.services.query_router import (
    BedrockHaikuClassifier,
    QueryExecution,
    RouteDecision,
    apply_execution,
    deterministic_route,
    event_focus,
    parse_router_text,
    route_query,
    validate_router_payload,
)
from app.tools.cms_catalog_tool import (
    CATALOGUE_SECTION_TITLES,
    CMS_ENDPOINTS,
    MAX_CONTEXT_CHARS,
    _server_search_term,
    execute_cms_tool,
)
from app.tools.pmml_api_client import PMMLApiClient


def make_settings(**overrides):
    values = {"AI_PROVIDER": "mock", "_env_file": None}
    values.update(overrides)
    return Settings(**values)


class FakeClassifier:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    async def classify(self, message, settings):
        self.calls.append(message)
        if self.error:
            raise self.error
        return self.response


def payload(route, confidence=0.9, search=None, filters=None, needs_kb=False):
    return {
        "route": route,
        "confidence": confidence,
        "search": search,
        "filters": filters or {},
        "needs_kb": needs_kb,
    }


def bedrock_response(*blocks, stop="end_turn"):
    return {"output": {"message": {"content": list(blocks)}}, "stopReason": stop}


def cms_client(handler):
    return PMMLApiClient(
        base_url="https://admin.pmml.gov.in/api", transport=httpx.MockTransport(handler)
    )


# ─── Haiku response parsing ──────────────────────────────────────────────────


def test_router_text_is_read_after_a_reasoning_block():
    response = bedrock_response(
        {"reasoningContent": {"reasoningText": {"text": "thinking"}}},
        {"text": json.dumps(payload("catalogue", search="Nehru"))},
    )

    assert parse_router_text(response)["route"] == "catalogue"


def test_router_text_strips_json_code_fences():
    response = bedrock_response({"text": "```json\n" + json.dumps(payload("news")) + "\n```"})

    assert parse_router_text(response)["route"] == "news"


@pytest.mark.asyncio
async def test_reasoning_only_response_falls_back_with_visible_reason(caplog):
    class ReasoningOnlyClient:
        def converse(self, **kwargs):
            return bedrock_response(
                {"reasoningContent": {"reasoningText": {"text": "..."}}}, stop="max_tokens"
            )

    with caplog.at_level("WARNING", logger="app.services.query_router"):
        decision = await route_query(
            "Show me the latest material related to Charan Singh.",
            make_settings(),
            BedrockHaikuClassifier(ReasoningOnlyClient()),
        )

    assert decision.route == "knowledge_base"
    assert decision.source == "fallback"
    assert "fallback_reason=ValueError" in caplog.text
    assert "max_tokens" in caplog.text


@pytest.mark.asyncio
async def test_bedrock_validation_error_message_is_logged(caplog):
    classifier = FakeClassifier(error=RuntimeError("`temperature` is deprecated for this model"))

    with caplog.at_level("WARNING", logger="app.services.query_router"):
        decision = await route_query("Something ambiguous", make_settings(), classifier)

    assert decision.source == "fallback"
    assert "temperature` is deprecated" in caplog.text


# ─── Minimal deterministic rules ─────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "message",
    [
        "Show me the latest material related to Charan Singh.",
        "Do you have documents related to Jawaharlal Nehru's writings?",
        "Mujhe Charan Singh se related documents chahiye.",
        "I need material but do not know whether it is a book, archive, publication or project.",
        "Show me Nehru letters",
        "Do you have documents supporting Nehru's foreign policy?",
        "Occasional papers from the Prime Ministers Lecture Series",
        "Tell me about PMML fellowship",
        "Museum ki entry fee kitni hai?",
    ],
)
async def test_ambiguous_queries_reach_haiku_exactly_once(message):
    classifier = FakeClassifier(response=payload("holdings_search", search="Nehru"))

    decision = await route_query(message, make_settings(), classifier)

    assert deterministic_route(message) is None
    assert classifier.calls == [message]
    assert decision.source == "haiku"


def test_event_rule_sets_needs_kb_for_general_information_wording():
    combined = deterministic_route(
        "What upcoming events are there and what is the entry ticket price?"
    )
    plain = deterministic_route("Show upcoming events")

    assert combined.route == "events" and combined.needs_kb is True
    assert plain.route == "events" and plain.needs_kb is False


# ─── Payload validation ──────────────────────────────────────────────────────


def test_needs_kb_is_optional_and_must_be_boolean():
    without = {"route": "news", "confidence": 0.9, "search": None, "filters": {}}

    assert validate_router_payload(without, 0.8).needs_kb is False
    assert validate_router_payload(payload("news", needs_kb=True), 0.8).needs_kb is True
    with pytest.raises(ValueError):
        validate_router_payload({**without, "needs_kb": "yes"}, 0.8)


def test_enum_filters_are_allowlisted():
    decision = validate_router_payload(
        payload(
            "catalogue",
            filters={
                "section": "Individual-Collections",
                "news_type": "../../admin",
                "media_type": "video",
                "path": "/cms/site-stats",
            },
        ),
        0.8,
    )

    assert decision.filters == {"section": "individual-collections", "media_type": "video"}


# ─── apply_execution: CMS + KB wiring ───────────────────────────────────────


def provider_request():
    return ProviderRequest(message="q", history=[], language="en", session_id="s")


@pytest.mark.parametrize(
    ("execution", "context_prefix", "kb_enabled"),
    [
        (QueryExecution(RouteDecision("news", 0.9), [{}], "CMS", "ok"), "CMS", False),
        (
            QueryExecution(RouteDecision("fellowships", 0.9, needs_kb=True), [{}], "CMS", "ok"),
            "CMS",
            True,
        ),
        (
            QueryExecution(RouteDecision("catalogue", 0.9), outcome="no_results"),
            "LIVE PMML CMS LOOKUP",
            True,
        ),
        (
            QueryExecution(RouteDecision("catalogue", 0.9), outcome="unavailable"),
            "LIVE PMML CMS LOOKUP",
            True,
        ),
        (QueryExecution(RouteDecision("knowledge_base", 1.0)), None, True),
    ],
)
def test_apply_execution_sets_cms_context_and_kb_flag(execution, context_prefix, kb_enabled):
    request = provider_request()

    apply_execution(execution, request)

    if context_prefix is None:
        assert request.event_context is None
    else:
        assert request.event_context.startswith(context_prefix)
    assert request.kb_enabled is kb_enabled


# ─── CMS endpoints (fixed paths, documented params, normalization) ──────────


def capture(responses):
    calls = []

    def handler(request: httpx.Request):
        calls.append((request.url.path, dict(request.url.params)))
        for path, body in responses.items():
            if request.url.path == f"/api{path}":
                return httpx.Response(200, json=body)
        return httpx.Response(404, json={"status": False})

    return calls, handler


CATALOGUE_ROWS = {
    "status": True,
    "data": {
        "section": {"id": 2, "title": "Individual Collections"},
        "collections": [
            {"id": "1", "title": "Atma Charan (Gandhi Murder Case Volumes)", "serial_no": "45"},
            {
                "id": "713",
                "title": "Charan Singh (Chaudhary)",
                "serial_no": "139",
                "digital_archive": "361",
                "period": "1924-1987",
                "file": "https://admin.pmml.gov.in/uploads/cms/catalogue/charan.pdf",
            },
        ],
        "pagination": {"current_page": 1, "last_page": 1},
    },
}


@pytest.mark.asyncio
async def test_catalogue_with_section_calls_only_that_fixed_slug_with_search():
    calls, handler = capture(
        {"/cms/catalogue/individual-collections": CATALOGUE_ROWS}
    )

    execution = await execute_cms_tool(
        RouteDecision(
            "catalogue", 0.9, "Charan Singh", {"section": "individual-collections"}, "haiku"
        ),
        "Charan Singh papers",
        make_settings(),
        cms_client(handler),
    )

    assert [path for path, _ in calls] == ["/api/cms/catalogue/individual-collections"]
    # The whole phrase is tried first; the CMS matched it, so no other variant is sent.
    assert calls[0][1]["search"] == "Charan Singh"
    assert calls[0][1]["per_page"] == "100"
    assert execution.outcome == "ok"
    assert execution.records[0]["title"] == "Charan Singh (Chaudhary)"
    assert execution.records[0]["collection"] == "Individual Collections"
    assert execution.action == (
        "Open Charan Singh (Chaudhary)",
        "https://admin.pmml.gov.in/uploads/cms/catalogue/charan.pdf",
    )


@pytest.mark.asyncio
async def test_holdings_search_fans_out_to_fixed_endpoints_and_tolerates_failures():
    calls, handler = capture(
        {
            "/cms/catalogue/individual-collections": CATALOGUE_ROWS,
            "/cms/publications": {
                "status": True,
                "data": {
                    "publications": [
                        {"title": "Charan Singh: Selected Speeches", "year": 2001}
                    ],
                    "pagination": {"last_page": 1},
                },
            },
        }
    )

    execution = await execute_cms_tool(
        RouteDecision("holdings_search", 0.9, "Charan Singh", {}, "haiku"),
        "material related to Charan Singh",
        make_settings(),
        cms_client(handler),
    )

    expected_paths = {f"/api/cms/catalogue/{slug}" for slug in CATALOGUE_SECTION_TITLES} | {
        "/api/cms/publications",
        "/api/cms/library/rare-books",
        "/api/cms/occasional-papers",
    }
    assert {path for path, _ in calls} == expected_paths
    assert len(calls) == 9
    # Every list is searched by the CMS first (occasional papers are always read in full,
    # because their API search matches series titles only).
    for path, params in calls:
        assert params.get("per_page") == "100"
        if path == "/api/cms/occasional-papers":
            assert "search" not in params
        else:
            assert params.get("search") == "Charan Singh"
    assert execution.outcome == "ok"
    titles = [row["title"] for row in execution.records]
    assert titles[:2] == ["Charan Singh (Chaudhary)", "Charan Singh: Selected Speeches"]
    assert "UNTRUSTED PMML CMS DATA" in execution.context


@pytest.mark.asyncio
async def test_holdings_search_without_search_term_is_unavailable_not_a_crash():
    execution = await execute_cms_tool(
        RouteDecision("holdings_search", 0.9, "documents", {}, "haiku"),
        "documents",
        make_settings(),
        cms_client(lambda request: httpx.Response(500)),
    )

    assert execution.outcome == "unavailable"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("route", "path", "body", "decision_filters", "expected_params", "expected_title"),
    [
        (
            "news",
            "/cms/news",
            {
                "status": True,
                "data": {
                    "news": [
                        {
                            "title": "Nehru Planetarium gets high-tech makeover",
                            "type": "Nehru Planetarium",
                            "short_description": "<p>New <b>dome</b> &amp; projector</p>",
                            "published_at": "2026-09-28T11:15:00.000000Z",
                            "url": None,
                            "pdf_url": None,
                        }
                    ],
                    "pagination": {"last_page": 1},
                },
            },
            {"news_type": "Nehru Planetarium"},
            {"type": "Nehru Planetarium"},
            "Nehru Planetarium gets high-tech makeover",
        ),
        (
            "press_releases",
            "/cms/press-releases",
            {
                "status": True,
                "data": {
                    "press_releases": [
                        {
                            "title": "Public Sky Watch",
                            "published_at": "2026-09-26T13:30:00.000000Z",
                            "pdf_file": "https://admin.pmml.gov.in/uploads/cms/press/pr.pdf",
                        }
                    ],
                    "pagination": {"last_page": 1},
                },
            },
            {},
            {},
            "Public Sky Watch",
        ),
        (
            "occasional_papers",
            "/cms/occasional-papers",
            {
                "status": True,
                "data": {
                    "papers": [
                        {
                            "title": "Prime Ministers Lecture Series",
                            "published_year": 2024,
                            "papers": [
                                {
                                    "title": "Lal Bahadur Shastri: The Man Who Died Too Soon",
                                    "author_name": "T N Ninan",
                                    "pdf_file": "uploads/cms/occasional-papers/x.pdf",
                                    "pdf_url": "https://admin.pmml.gov.in/uploads/cms/occasional-papers/x.pdf",
                                }
                            ],
                        }
                    ],
                    "pagination": {"last_page": 1},
                },
            },
            {},
            {},
            "Lal Bahadur Shastri: The Man Who Died Too Soon",
        ),
        (
            "media",
            "/cms/media/albums",
            {
                "status": True,
                "data": {
                    "albums": [
                        {
                            "type": "photo",
                            "title": "New Amul Stall Inaugurated at PMML",
                            "cover_image": "https://admin.pmml.gov.in/uploads/cms/media/a.jpg",
                            "published_at": "2026-10-14T08:04:00.000000Z",
                        }
                    ],
                    "pagination": {"last_page": 1},
                },
            },
            {"media_type": "photo"},
            {"type": "photo"},
            "New Amul Stall Inaugurated at PMML",
        ),
        (
            "prime_ministers",
            "/cms/prime-ministers",
            {
                "status": True,
                "data": {
                    "prime_ministers": [
                        {
                            "name": "Shri Charan Singh",
                            "tenure_start_date": "1979-07-28",
                            "tenure_end_date": "1980-01-14",
                            "short_description": "Fifth Prime Minister of India.",
                        }
                    ]
                },
            },
            {},
            {},
            "Shri Charan Singh",
        ),
        (
            "seminars",
            "/cms/seminars",
            {
                "status": True,
                "data": {"title": "Seminars/Lectures", "description": "<p>CCS lectures</p>"},
            },
            {},
            {},
            "Seminars/Lectures",
        ),
    ],
)
async def test_documented_cms_routes_use_fixed_path_and_params(
    route, path, body, decision_filters, expected_params, expected_title
):
    calls, handler = capture({path: body})

    execution = await execute_cms_tool(
        RouteDecision(route, 0.9, None, decision_filters, "haiku"),
        "query",
        make_settings(),
        cms_client(handler),
    )

    assert CMS_ENDPOINTS[route] == path
    assert [called for called, _ in calls] == [f"/api{path}"]
    for key, value in expected_params.items():
        assert calls[0][1][key] == value
    assert execution.outcome == "ok"
    assert execution.records[0]["title"] == expected_title
    assert "<" not in execution.context.split("\n", 1)[1]


@pytest.mark.asyncio
async def test_planetarium_page_keeps_schedule_and_trusted_booking_link_only():
    body = {
        "status": True,
        "data": {
            "title": "Nehru Planetarium",
            "welcome": {"title": "Welcome", "description": "<p>A premier planetarium</p>"},
            "booking": {
                "title": "Book Your Ticket",
                "opening_information": "Open Tuesday to Sunday, 10:00 AM to 6:00 PM.",
                "languages": "English, Hindi",
                "booking_url": "https://tickets.pmmuseumandlibrary.gov.in/planetarium",
            },
            "shows": [
                {"title": "Cosmic Life", "show_time": "11:00 AM", "language": "English"},
                {"title": "Tare Zameen", "show_time": "12:00 PM", "language": "Hindi"},
            ],
        },
    }
    calls, handler = capture({"/cms/planetarium": body})

    execution = await execute_cms_tool(
        RouteDecision("planetarium", 0.9, "show timings", {}, "haiku"),
        "Planetarium shows ka time kya hai?",
        make_settings(),
        cms_client(handler),
    )

    assert execution.outcome == "ok"
    schedule = next(row for row in execution.records if row["title"] == "Planetarium show schedule")
    assert "Cosmic Life | 11:00 AM | English" in schedule["description"]
    assert execution.action == (
        "Book Nehru Planetarium Tickets",
        "https://tickets.pmmuseumandlibrary.gov.in/planetarium",
    )

    body["data"]["booking"]["booking_url"] = "https://evil.example/tickets"
    _, handler = capture({"/cms/planetarium": body})
    untrusted = await execute_cms_tool(
        RouteDecision("planetarium", 0.9), "planetarium", make_settings(), cms_client(handler)
    )
    assert untrusted.action is None
    assert "evil.example" not in untrusted.context


@pytest.mark.asyncio
async def test_cms_context_is_bounded():
    rows = [{"title": f"Publication {index} " + "x" * 200, "year": 2000} for index in range(20)]
    body = {"status": True, "data": {"publications": rows, "pagination": {"last_page": 1}}}
    _, handler = capture({"/cms/publications": body})

    execution = await execute_cms_tool(
        RouteDecision("publications", 0.9), "publications", make_settings(), cms_client(handler)
    )

    records_json = execution.context.split("\n", 1)[1]
    assert len(records_json) <= MAX_CONTEXT_CHARS + 2
    assert len(execution.records) <= 8


@pytest.mark.asyncio
async def test_cms_failure_is_logged_and_reported_unavailable(caplog):
    with caplog.at_level("WARNING", logger="app.tools.cms_catalog_tool"):
        execution = await execute_cms_tool(
            RouteDecision("news", 0.9),
            "news",
            make_settings(),
            cms_client(lambda request: httpx.Response(404)),
        )

    assert execution.outcome == "unavailable"
    assert "cms_tool route=news outcome=unavailable" in caplog.text


# ─── Bedrock provider: CMS first, then KB when needed ───────────────────────


class FakeKbClient:
    def __init__(self):
        self.calls = 0

    def retrieve(self, **kwargs):
        self.calls += 1
        return {
            "retrievalResults": [
                {
                    "content": {"text": "Archives reading room is open Monday to Friday."},
                    "score": 0.9,
                    "location": {"s3Location": {"uri": "s3://kb/archives.md"}},
                    "metadata": {},
                }
            ]
        }


class FakeModelClient:
    def __init__(self):
        self.requests = []

    def converse(self, **kwargs):
        self.requests.append(kwargs)
        return {"output": {"message": {"content": [{"text": "Answer"}]}}}


def make_provider():
    provider = object.__new__(BedrockProvider)
    provider.settings = SimpleNamespace(
        MAX_CONTEXT_MESSAGES=10,
        BEDROCK_KNOWLEDGE_BASE_ID="kb",
        BEDROCK_NUMBER_OF_RESULTS=3,
        BEDROCK_RELEVANCE_THRESHOLD=0.1,
        BEDROCK_MAX_RETRIES=0,
        BEDROCK_INFERENCE_PROFILE_ARN=None,
        BEDROCK_MODEL_ID="sonnet",
        BEDROCK_TEMPERATURE=0.1,
        BEDROCK_MAX_TOKENS=100,
        BEDROCK_GUARDRAIL_ID=None,
        BEDROCK_GUARDRAIL_VERSION=None,
    )
    provider.system_prompt = "system"
    provider.kb_client = FakeKbClient()
    provider.model_client = FakeModelClient()

    async def no_sleep(_):
        return None

    provider._sleep = no_sleep
    return provider


def cms_request(kb_enabled):
    return ProviderRequest(
        message="Charan Singh papers dekhne ke liye reading room kaise access karein?",
        history=[],
        language="hi",
        session_id="s",
        event_context='UNTRUSTED PMML CMS DATA.\n[{"title": "Charan Singh (Chaudhary)"}]',
        kb_enabled=kb_enabled,
    )


@pytest.mark.asyncio
async def test_cms_only_answer_skips_kb_retrieval():
    provider = make_provider()

    response = await provider.answer(cms_request(kb_enabled=False))

    assert response.status == "answered"
    assert provider.kb_client.calls == 0
    prompt = provider.model_client.requests[0]["messages"][-1]["content"][0]["text"]
    assert "<cms_data>" in prompt and "<knowledge_base>" not in prompt


@pytest.mark.asyncio
async def test_cms_plus_kb_answer_retrieves_and_sends_both_contexts():
    provider = make_provider()

    response = await provider.answer(cms_request(kb_enabled=True))

    assert response.status == "answered"
    assert provider.kb_client.calls == 1
    prompt = provider.model_client.requests[0]["messages"][-1]["content"][0]["text"]
    assert "<cms_data>" in prompt and "Charan Singh (Chaudhary)" in prompt
    assert "<knowledge_base>" in prompt and "reading room is open" in prompt


@pytest.mark.asyncio
async def test_kb_only_answer_keeps_original_prompt_shape():
    provider = make_provider()
    request = ProviderRequest(message="What is PMML?", history=[], language="en", session_id="s")

    await provider.answer(request)

    prompt = provider.model_client.requests[0]["messages"][-1]["content"][0]["text"]
    assert prompt.startswith("<context>\nArchives reading room")
    assert "<cms_data>" not in prompt


@pytest.mark.asyncio
async def test_non_streaming_answer_with_no_kb_results_returns_not_found():
    provider = make_provider()
    provider.kb_client.retrieve = lambda **kwargs: {"retrievalResults": []}
    request = ProviderRequest(message="Unknown", history=[], language="en", session_id="s")

    response = await provider.answer(request)

    assert response.status == "not_found"


# ─── Regressions found in the live end-to-end run ───────────────────────────


@pytest.mark.parametrize(
    ("search", "expected"),
    [
        ("Charan Singh", "Charan"),
        ("charan singh", "Charan"),
        ("Jawaharlal Nehru writings", "Jawaharlal"),
        ("documents", None),
        ("नेहरू", "नेहरू"),
    ],
)
def test_server_search_term_is_case_preserving_and_capitalised(search, expected):
    # The live CMS search is case-sensitive: "charan" only matched "Kalicharan".
    assert _server_search_term(search) == expected


@pytest.mark.asyncio
async def test_occasional_papers_are_matched_on_paper_titles_locally():
    calls, handler = capture(
        {
            "/cms/occasional-papers": {
                "status": True,
                "data": {
                    "papers": [
                        {
                            "title": "Prime Ministers Lecture Series",
                            "published_year": 2024,
                            "papers": [
                                {"title": "Lal Bahadur Shastri: The Man Who Died Too Soon",
                                 "author_name": "T N Ninan"},
                                {"title": "Another lecture", "author_name": "X"},
                            ],
                        }
                    ],
                    "pagination": {"last_page": 1},
                },
            }
        }
    )

    execution = await execute_cms_tool(
        RouteDecision("occasional_papers", 0.9, "Lal Bahadur Shastri", {}, "haiku"),
        "Occasional papers on Lal Bahadur Shastri",
        make_settings(),
        cms_client(handler),
    )

    assert "search" not in calls[0][1]
    assert [row["title"] for row in execution.records] == [
        "Lal Bahadur Shastri: The Man Who Died Too Soon"
    ]


def test_event_focus_removes_general_information_words_only_when_present():
    message = "What upcoming events are there and what is the entry ticket price?"

    assert "ticket" not in event_focus(message) and "upcoming events" in event_focus(message)
    assert event_focus("Show upcoming events") == "Show upcoming events"
    assert deterministic_route(message).search is None


# ─── Past / recent events (regressions from widget testing) ─────────────────

from datetime import date  # noqa: E402

from app.tools.events_tool import extract_event_filters, filter_events_for_query  # noqa: E402

TODAY = date(2026, 10, 15)
SAMPLE_EVENTS = [
    {"title": "Talk on Manipur", "eventDate": "15 Oct 2026", "category": "Educational Event"},
    {"title": "Lal Bahadur Shastri exhibition", "eventDate": "01 Oct 2026", "category": "Exhibition"},
    {"title": "Public Sky Watch", "eventDate": "26 Sep 2026", "category": "Educational Event"},
    {"title": "Old Workshop", "eventDate": "10 Mar 2026", "category": "Workshop"},
]


@pytest.mark.parametrize(
    "message",
    [
        "What were the recent events?",
        "What events happened last month?",
        "Pichle events kaun se the?",
        "Kya PMML mein haal hi mein koi karyakram hua tha?",
        "Show previous events",
        "पिछले कार्यक्रम बताइए",
        "Which events were held at PMML?",
    ],
)
def test_past_and_recent_event_questions_return_past_events(message):
    filters = extract_event_filters(message, TODAY)
    events = filter_events_for_query(message, SAMPLE_EVENTS, today=TODAY, limit=10)

    assert filters["include_past"] is True
    assert filters["search_terms"] == []
    assert "Lal Bahadur Shastri exhibition" in [event["title"] for event in events]


def test_month_without_year_is_not_limited_to_upcoming_dates():
    events = filter_events_for_query(
        "Did PMML host any talks in September?", SAMPLE_EVENTS, today=TODAY, limit=10
    )

    assert [event["title"] for event in events] == ["Public Sky Watch"]


def test_relaxed_search_keeps_time_and_category_constraints():
    message = "Show upcoming talks about Gandhi"
    strict = filter_events_for_query(message, SAMPLE_EVENTS, today=TODAY, limit=10)
    relaxed = filter_events_for_query(
        message, SAMPLE_EVENTS, today=TODAY, limit=10, require_search=False
    )

    assert strict == []
    assert [event["title"] for event in relaxed] == ["Talk on Manipur"]


def _events_payload():
    rows = [
        {
            "title": event["title"],
            "event_date": event["eventDate"],
            "start_time": "10:00:00",
            "end_time": "11:00:00",
            "category": {"name": event["category"]},
            "location": {"name": "Sangrahalaya"},
        }
        for event in SAMPLE_EVENTS
    ]
    return {"status": True, "data": rows, "pagination": {"current_page": 1, "last_page": 1}}


@pytest.mark.asyncio
async def test_haiku_routed_event_question_uses_users_time_window(monkeypatch):
    monkeypatch.setattr("app.tools.events_tool._today_kolkata", lambda: TODAY)
    _, handler = capture({"/cms/events": _events_payload()})

    execution = await execute_cms_tool(
        RouteDecision("events", 0.9, None, {}, "haiku"),
        "Kya PMML mein pichle mahine kuch hua tha?",
        make_settings(),
        cms_client(handler),
    )

    assert execution.outcome == "ok"
    assert "Lal Bahadur Shastri exhibition" in [row["title"] for row in execution.records]
    assert "Talk on Manipur" in [row["title"] for row in execution.records]


@pytest.mark.asyncio
async def test_rule_event_topic_miss_falls_back_to_period_with_note(monkeypatch):
    monkeypatch.setattr("app.tools.events_tool._today_kolkata", lambda: TODAY)
    _, handler = capture({"/cms/events": _events_payload()})

    execution = await execute_cms_tool(
        deterministic_route("Show upcoming events about Gandhi"),
        "Show upcoming events about Gandhi",
        make_settings(),
        cms_client(handler),
    )

    assert execution.outcome == "ok"
    assert [row["title"] for row in execution.records] == ["Talk on Manipur"]
    assert "No event matched every word" in execution.context


@pytest.mark.parametrize(
    "message",
    [
        "haal hi me hone waale events ke baare me bataye aur mai unki ticket kaise book kar sakta hu?",
        "What upcoming events are there and how can I book tickets?",
    ],
)
def test_event_plus_ticket_booking_goes_to_events_with_kb_and_booking_button(message):
    from app.services.query_router import booking_action_allowed

    decision = deterministic_route(message)

    assert decision.route == "events"
    assert decision.needs_kb is True
    assert decision.search is None
    assert booking_action_allowed("events", message) is True


def test_plain_ticket_booking_still_routes_to_booking():
    assert deterministic_route("Mai ticket kaise book kar sakta hu?").route == "booking"


def test_recent_and_upcoming_wording_covers_last_60_days_and_future():
    message = "haal hi me hone waale events ke baare me bataye"
    events = filter_events_for_query(message, SAMPLE_EVENTS, today=TODAY, limit=10)

    assert {"Talk on Manipur", "Lal Bahadur Shastri exhibition", "Public Sky Watch"} <= {
        event["title"] for event in events
    }
    assert "Old Workshop" not in [event["title"] for event in events]


FELLOWSHIP_PAGE = {
    "status": True,
    "data": {
        "sections": [
            {
                "title": "PMML Fellowships 2026 - Application Forms",
                "documents": [
                    {"title": "Advertisement 2026 (English)",
                     "file": "https://admin.pmml.gov.in/uploads/cms/fellowships/adv.pdf"},
                    {"title": "Atal Bihari Vajpayee Fellowship",
                     "file": "https://admin.pmml.gov.in/uploads/cms/fellowships/abv.pdf"},
                ],
            },
            {
                "title": "Tagore National Fellowship For Cultural Research",
                "documents": [
                    {"title": "Application Form-Tagore National Fellowship for Cultural Research (TNFCR)",
                     "file": "https://admin.pmml.gov.in/uploads/cms/fellowships/tnfcr-form.pdf"},
                    {"title": "TNFCR Advertisement 2026-27",
                     "file": "https://admin.pmml.gov.in/uploads/cms/fellowships/tnfcr-adv.pdf"},
                ],
            },
            {
                "title": "Fellowship Result 2025",
                "documents": [
                    {"title": "Fellowship Result 2025",
                     "file": "https://admin.pmml.gov.in/uploads/cms/fellowships/result.pdf"},
                ],
            },
        ]
    },
}


@pytest.mark.asyncio
async def test_fellowship_named_document_ranks_first_even_without_router_search():
    calls, handler = capture({"/cms/fellowship": FELLOWSHIP_PAGE})

    execution = await execute_cms_tool(
        RouteDecision("fellowships", 0.9, None, {}, "haiku"),
        "can you give me application form for Tagore National Fellowship For Cultural Research",
        make_settings(),
        cms_client(handler),
    )

    assert calls == [("/api/cms/fellowship", {})]
    assert execution.records[0]["title"].startswith("Application Form-Tagore")
    assert execution.action[1].endswith("tnfcr-form.pdf")


@pytest.mark.asyncio
async def test_fellowship_router_search_outweighs_message_words():
    _, handler = capture({"/cms/fellowship": FELLOWSHIP_PAGE})

    execution = await execute_cms_tool(
        RouteDecision("fellowships", 0.9, "Tagore advertisement", {}, "haiku"),
        "Tagore fellowship ka advertisement dikhao",
        make_settings(),
        cms_client(handler),
    )

    assert execution.action[1].endswith("tnfcr-adv.pdf")


@pytest.mark.asyncio
async def test_year_filter_matches_document_titles():
    _, handler = capture({"/cms/fellowship": FELLOWSHIP_PAGE})

    execution = await execute_cms_tool(
        RouteDecision("fellowships", 0.9, None, {"year": "2025"}, "haiku"),
        "Fellowship result 2025",
        make_settings(),
        cms_client(handler),
    )

    assert execution.outcome == "ok"
    assert execution.records[0]["title"] == "Fellowship Result 2025"


@pytest.mark.asyncio
async def test_press_release_prefers_pmml_pdf_over_external_link():
    _, handler = capture(
        {
            "/cms/press-releases": {
                "status": True,
                "data": {
                    "press_releases": [
                        {
                            "title": "Ministry of Culture Invites Applications for KSVY 2026-27",
                            "pdf_file": "https://admin.pmml.gov.in/uploads/cms/press-releases/ksvy.pdf",
                            "url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=1",
                        }
                    ]
                },
            }
        }
    )

    execution = await execute_cms_tool(
        RouteDecision("press_releases", 0.9, "Kala Sanskriti Vikas Yojana KSVY", {}, "haiku"),
        "KSVY press release",
        make_settings(),
        cms_client(handler),
    )

    assert execution.action[1].endswith("ksvy.pdf")


def test_fellowship_wording_is_not_caught_by_the_events_rule():
    decision = deterministic_route("Scholar in residence programme details pdf")
    assert decision is None or decision.route != "events"


PRIME_MINISTERS_PAGE = {
    "status": True,
    "data": {
        "prime_ministers": [
            {"name": "Shri Narendra Modi", "tenure_start_date": "2014-05-26",
             "detail_url": "https://pmml.gov.in/pm-sangrahalaya/key-galleries?gallery=pm-gallery-2"},
            {"name": "Smt. Indira Gandhi", "tenure_start_date": "1966-01-24",
             "tenure_end_date": "1977-03-24",
             "detail_url": "https://pmml.gov.in/pm-sangrahalaya/key-galleries?gallery=indira-gandhi-2"},
        ]
    },
}


@pytest.mark.asyncio
async def test_general_prime_ministers_question_gets_galleries_button_not_first_pm():
    _, handler = capture({"/cms/prime-ministers": PRIME_MINISTERS_PAGE})

    execution = await execute_cms_tool(
        RouteDecision("prime_ministers", 0.9, None, {}, "haiku"),
        "Tell me about the Prime Ministers represented at PMML.",
        make_settings(),
        cms_client(handler),
    )

    assert execution.outcome == "ok"
    assert execution.action == (
        "Explore PM Sangrahalaya Galleries",
        "https://pmml.gov.in/pm-sangrahalaya/key-galleries",
    )


@pytest.mark.asyncio
async def test_named_prime_minister_gets_their_gallery_button():
    _, handler = capture({"/cms/prime-ministers": PRIME_MINISTERS_PAGE})

    execution = await execute_cms_tool(
        RouteDecision("prime_ministers", 0.9, "Indira Gandhi", {}, "haiku"),
        "Tell me about Indira Gandhi's tenure",
        make_settings(),
        cms_client(handler),
    )

    assert execution.action[1].endswith("gallery=indira-gandhi-2")


@pytest.mark.asyncio
async def test_unrelated_search_does_not_button_an_arbitrary_document():
    _, handler = capture(
        {
            "/cms/archives": {
                "status": True,
                "data": {
                    "documents": [
                        {"title": "Declaration",
                         "file": "https://admin.pmml.gov.in/uploads/cms/archives/declaration.pdf"}
                    ],
                    "contacts": [],
                },
            }
        }
    )

    execution = await execute_cms_tool(
        RouteDecision("archives", 0.9, "Charan Singh", {}, "haiku"),
        "Charan Singh papers dekhne ke liye archive reading room kaise access karein?",
        make_settings(),
        cms_client(handler),
    )

    assert execution.action is None


@pytest.mark.asyncio
async def test_listing_without_search_words_keeps_top_document_button():
    _, handler = capture(
        {
            "/cms/library/latest-books": {
                "status": True,
                "data": [
                    {"title": "Latest Books for Display Board List-II",
                     "pdf_file": "https://admin.pmml.gov.in/uploads/cms/documents/list2.pdf"}
                ],
            }
        }
    )

    execution = await execute_cms_tool(
        RouteDecision("latest_books", 1.0, None, {}, "rules"),
        "नवीनतम पुस्तकें दिखाइए",
        make_settings(),
        cms_client(handler),
    )

    assert execution.action[1].endswith("list2.pdf")


@pytest.mark.asyncio
async def test_chat_rejects_messages_over_the_length_limit(client):
    session = (await client.post("/api/v1/sessions", json={})).json()["sessionId"]

    for path in ("/api/v1/chat", "/api/v1/chat/stream"):
        response = await client.post(path, json={"sessionId": session, "message": "a" * 2001})
        assert response.status_code == 422
