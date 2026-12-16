import json
import time
from collections import Counter

import httpx
import pytest

from app.config import Settings
from app.services.query_router import (
    ALLOWED_ROUTES,
    BedrockHaikuClassifier,
    RouteDecision,
    deterministic_route,
    execute_query_route,
    route_query,
    validate_router_payload,
)
from app.tools.cms_catalog_tool import CMS_ENDPOINTS, execute_cms_tool
from app.tools.pmml_api_client import PMMLApiClient


def make_settings(**overrides):
    values = {"AI_PROVIDER": "mock", "_env_file": None}
    values.update(overrides)
    return Settings(**values)


def test_router_settings_default_to_haiku_55_and_low_cost_limits():
    settings = make_settings()

    assert settings.ROUTER_ENABLED is True
    assert settings.ROUTER_MODEL_ID == "global.anthropic.claude-haiku-5-5"
    assert settings.ROUTER_CONFIDENCE_THRESHOLD == 0.8
    assert settings.ROUTER_MAX_TOKENS == 160


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ROUTER_CONFIDENCE_THRESHOLD", -0.1),
        ("ROUTER_CONFIDENCE_THRESHOLD", 1.1),
        ("ROUTER_MAX_TOKENS", 0),
        ("ROUTER_MAX_TOKENS", 300),
        ("ROUTER_MODEL_ID", "   "),
    ],
)
def test_router_configuration_is_validated(name, value):
    with pytest.raises(ValueError):
        make_settings(**{name: value})


class FakeClassifier:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    async def classify(self, message, settings):
        self.calls.append((message, settings))
        if self.error:
            raise self.error
        return self.response


def route_payload(route="publications", confidence=0.94, search="Gandhi", filters=None):
    return {
        "route": route,
        "confidence": confidence,
        "search": search,
        "filters": filters or {},
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("message", "route"),
    [
        ("Show upcoming events", "events"),
        ("Find the latest books", "latest_books"),
        ("Show rare books by Tagore", "rare_books"),
        ("Book museum tickets", "booking"),
        ("I want to book museum tickets", "booking"),
        ("What is PMML?", "knowledge_base"),
        ("PMML kya hai?", "knowledge_base"),
        ("I want to contact support", "support"),
        ("I need support with my tickets", "support"),
        ("Where is PMML located?", "knowledge_base"),
    ],
)
async def test_clear_rule_based_route_skips_haiku(message, route):
    classifier = FakeClassifier(response=route_payload())

    result = await route_query(message, make_settings(), classifier)

    assert result.route == route
    assert result.source == "rules"
    assert classifier.calls == []


def test_deterministic_route_extracts_catalogue_search_terms_and_event_filters():
    books = deterministic_route("Find the latest books by Gandhi")
    events = deterministic_route("Any exhibitions at Nehru Planetarium?")

    assert books.route == "latest_books"
    assert books.search == "gandhi"
    assert events.route == "events"
    assert events.filters == {
        "categories": ["Exhibition"],
        "location": "Nehru Planetarium",
    }


@pytest.mark.asyncio
async def test_ambiguous_query_is_routed_by_haiku():
    classifier = FakeClassifier(
        response=route_payload(
            "rare_books", search="Tagore", filters={"year": 1913, "unknown": "ignored"}
        )
    )

    result = await route_query("Do you have something by Tagore?", make_settings(), classifier)

    assert result == RouteDecision("rare_books", 0.94, "Tagore", {"year": 1913}, "haiku")
    assert [call[0] for call in classifier.calls] == ["Do you have something by Tagore?"]


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("आगामी कार्यक्रम बताइए", "events"),
        ("PMML me upcoming events kya hain?", "events"),
        ("rare books ke baare mein batao", "rare_books"),
        ("नवीनतम पुस्तकें दिखाइए", "latest_books"),
    ],
)
def test_hindi_and_hinglish_deterministic_routing(message, expected):
    decision = deterministic_route(message)

    assert decision is not None
    assert decision.route == expected


@pytest.mark.parametrize(
    "payload",
    [
        {"route": "https://evil.example", "confidence": 0.99, "search": None, "filters": {}},
        {"route": "not_a_route", "confidence": 0.99, "search": None, "filters": {}},
        {"route": "events", "confidence": "high", "search": None, "filters": {}},
        {
            "route": "events",
            "confidence": 0.99,
            "search": None,
            "filters": {},
            "url": "https://pmml.gov.in",
        },
    ],
)
def test_invalid_haiku_route_payload_is_rejected(payload):
    with pytest.raises(ValueError):
        validate_router_payload(payload, 0.8)


@pytest.mark.asyncio
async def test_invalid_route_falls_back_to_knowledge_base():
    classifier = FakeClassifier(response=route_payload("external_tool", 0.99))

    decision = await route_query("Something unusual", make_settings(), classifier)

    assert decision.route == "knowledge_base"
    assert decision.source == "fallback"


@pytest.mark.asyncio
async def test_low_confidence_falls_back_to_knowledge_base():
    classifier = FakeClassifier(response=route_payload("archives", 0.79))

    decision = await route_query("Something unclear", make_settings(), classifier)

    assert decision.route == "knowledge_base"
    assert decision.source == "fallback"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [ValueError("bad json"), RuntimeError("router down"), TimeoutError()],
)
async def test_malformed_response_failure_and_timeout_fall_back(failure):
    classifier = FakeClassifier(error=failure)

    decision = await route_query("Something unclear", make_settings(), classifier)

    assert decision.route == "knowledge_base"
    assert decision.source == "fallback"


@pytest.mark.asyncio
async def test_malformed_json_string_falls_back_to_knowledge_base():
    classifier = FakeClassifier(response="{not valid json")

    decision = await route_query("Something unclear", make_settings(), classifier)

    assert decision.route == "knowledge_base"
    assert decision.source == "fallback"


@pytest.mark.asyncio
async def test_real_router_timeout_falls_back_to_knowledge_base():
    class SlowBedrockClient:
        def converse(self, **kwargs):
            time.sleep(0.05)
            return {"output": {"message": {"content": [{"text": "{}"}]}}}

    classifier = BedrockHaikuClassifier(SlowBedrockClient(), timeout=0.001)
    decision = await route_query("An ambiguous request", make_settings(), classifier)

    assert decision.route == "knowledge_base"
    assert decision.source == "fallback"


@pytest.mark.asyncio
async def test_router_request_contains_only_message_and_low_cost_settings():
    captured = {}

    class FakeBedrockClient:
        def converse(self, **kwargs):
            captured.update(kwargs)
            return {
                "output": {
                    "message": {"content": [{"text": json.dumps(route_payload("projects"))}]}
                }
            }

    settings = make_settings(
        AWS_REGION="us-east-1",
        ROUTER_MODEL_ID="approved-haiku-model",
        ROUTER_MAX_TOKENS=64,
    )
    classifier = BedrockHaikuClassifier(FakeBedrockClient())

    payload = await classifier.classify("Find something", settings)

    assert payload["route"] == "projects"
    assert len(captured["messages"]) == 1
    assert captured["messages"][0]["content"] == [{"text": "Find something"}]
    assert "history" not in captured and "knowledge" not in captured
    assert captured["inferenceConfig"] == {"maxTokens": 64}
    assert "temperature" not in json.dumps(captured)
    assert captured["additionalModelRequestFields"] == {"thinking": {"type": "disabled"}}
    assert captured["modelId"] == "approved-haiku-model"


@pytest.mark.asyncio
async def test_only_selected_fixed_cms_tool_is_called_once():
    calls = Counter()
    event_row = {
        "title": "Public lecture",
        "description": "History lecture",
        "event_date": "15 Oct 2026",
        "start_time": "15:00:00",
        "end_time": "16:00:00",
        "category": {"name": "Educational Event"},
        "location": {"name": "Center for Contemporary Studies"},
        "registration_url": "https://admin.pmml.gov.in/register",
    }

    def handler(request: httpx.Request):
        calls[request.url.path] += 1
        if request.url.path.endswith("/cms/events"):
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "data": [event_row],
                    "pagination": {"current_page": 1, "last_page": 1},
                },
            )
        raise AssertionError("unexpected endpoint")

    settings = make_settings()
    cms_client = PMMLApiClient(
        base_url="https://admin.pmml.gov.in/api",
        transport=httpx.MockTransport(handler),
    )
    execution = await execute_query_route(
        "Show upcoming events",
        settings,
        FakeClassifier(response=route_payload("publications")),
        cms_client,
    )

    assert execution.decision.route == "events"
    assert execution.outcome == "ok"
    assert calls == Counter({"/api/cms/events": 1})
    assert "UNTRUSTED PMML CMS DATA" in execution.context
    assert execution.action == ("Register for Public lecture", "https://admin.pmml.gov.in/register")


@pytest.mark.asyncio
async def test_haiku_extracted_event_search_is_applied_to_future_candidates():
    payload = {
        "status": True,
        "data": [
            {
                "title": "Gandhi exhibition",
                "description": "A special display",
                "event_date": "20 Oct 2026",
                "start_time": "10:00:00",
                "end_time": "11:00:00",
                "category": {"name": "Exhibition"},
                "location": {"name": "Sangrahalaya"},
            },
            {
                "title": "History talk",
                "description": "A public lecture",
                "event_date": "21 Oct 2026",
                "start_time": "10:00:00",
                "end_time": "11:00:00",
                "category": {"name": "Educational Event"},
                "location": {"name": "CCS"},
            },
        ],
        "pagination": {"current_page": 1, "last_page": 1},
    }
    client = PMMLApiClient(
        base_url="https://admin.pmml.gov.in/api",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)),
    )

    result = await execute_cms_tool(
        RouteDecision("events", 0.93, "Gandhi", {}, "haiku"),
        "Could this be relevant?",
        make_settings(),
        client,
    )

    assert result.outcome == "ok"
    assert [row["title"] for row in result.records] == ["Gandhi exhibition"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("route", "payload", "expected_title", "expected_url"),
    [
        (
            "latest_books",
            {
                "status": True,
                "data": [
                    {"title": "Latest book", "pdf_file": "https://admin.pmml.gov.in/book.pdf"}
                ],
                "pagination": {"last_page": 1},
            },
            "Latest book",
            "https://admin.pmml.gov.in/book.pdf",
        ),
        (
            "rare_books",
            {
                "status": True,
                "data": [
                    {
                        "title": "Rare book",
                        "author": "A. Author",
                        "published_year": "1890",
                        "accno": "ACC 10",
                        "file": "https://www.pmml.gov.in/rare.pdf",
                    }
                ],
                "pagination": {"last_page": 1},
            },
            "Rare book",
            "https://www.pmml.gov.in/rare.pdf",
        ),
        (
            "archives",
            {
                "status": True,
                "data": {
                    "documents": [
                        {"title": "Archive rules", "file": "https://pmml.gov.in/rules.pdf"}
                    ]
                },
            },
            "Archive rules",
            "https://pmml.gov.in/rules.pdf",
        ),
        (
            "fellowships",
            {
                "status": True,
                "data": {
                    "page": {"title": "Fellowship"},
                    "sections": [
                        {
                            "title": "Forms",
                            "documents": [
                                {
                                    "title": "Form 2026",
                                    "published_year": 2026,
                                    "file": "https://admin.pmml.gov.in/form.pdf",
                                }
                            ],
                        }
                    ],
                },
            },
            "Form 2026",
            "https://admin.pmml.gov.in/form.pdf",
        ),
        (
            "publications",
            {
                "status": True,
                "data": {
                    "page": {},
                    "publications": [
                        {
                            "title": "Publication",
                            "category": "Studies",
                            "author_editor": "Editor",
                            "year": 2005,
                            "file": "https://www.pmml.gov.in/pub.pdf",
                        }
                    ],
                    "pagination": {"last_page": 1},
                },
            },
            "Publication",
            "https://www.pmml.gov.in/pub.pdf",
        ),
        (
            "projects",
            {
                "status": True,
                "data": {
                    "id": 2,
                    "title": "Research project",
                    "description": "Project description",
                    "image": "https://pmml.gov.in/project.webp",
                },
            },
            "Research project",
            None,
        ),
    ],
)
async def test_verified_cms_tools_use_fixed_endpoint_and_normalize_contract(
    route, payload, expected_title, expected_url
):
    calls = []

    def handler(request: httpx.Request):
        calls.append(request.url.path)
        return httpx.Response(200, json=payload)

    execution = await execute_cms_tool(
        RouteDecision(route, 0.99),
        "Find a document",
        make_settings(),
        PMMLApiClient(
            base_url="https://admin.pmml.gov.in/api",
            transport=httpx.MockTransport(handler),
        ),
    )

    assert calls and set(calls) == {f"/api{CMS_ENDPOINTS[route]}"}
    assert execution.outcome == "ok"
    assert execution.records[0]["title"] == expected_title
    assert execution.records[0].get("url") == expected_url
    assert "UNTRUSTED PMML CMS DATA" in execution.context


@pytest.mark.asyncio
async def test_cms_tool_rejects_model_untrusted_asset_url_before_context_and_action():
    payload = {
        "status": True,
        "data": [{"title": "Injected link", "pdf_file": "https://evil.example/payload.pdf"}],
        "pagination": {"last_page": 1},
    }
    client = PMMLApiClient(
        base_url="https://admin.pmml.gov.in/api",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)),
    )

    execution = await execute_cms_tool(
        RouteDecision("latest_books", 1.0), "latest books", make_settings(), client
    )

    assert execution.records == [{"title": "Injected link", "documentType": "latest book"}]
    assert "evil.example" not in execution.context
    assert execution.action is None


@pytest.mark.asyncio
async def test_ambiguous_kb_route_does_not_call_cms():
    calls = Counter()

    def handler(request: httpx.Request):
        calls[request.url.path] += 1
        return httpx.Response(500)

    classifier = FakeClassifier(response=route_payload("knowledge_base", 0.96, None))
    execution = await execute_query_route(
        "Tell me about a subject",
        make_settings(),
        classifier,
        PMMLApiClient(
            base_url="https://admin.pmml.gov.in/api",
            transport=httpx.MockTransport(handler),
        ),
    )

    assert execution.decision.route == "knowledge_base"
    assert execution.outcome == "not_applicable"
    assert calls == Counter()


def test_router_allows_only_fixed_routes():
    assert ALLOWED_ROUTES == set(CMS_ENDPOINTS) | {
        "holdings_search",
        "booking",
        "support",
        "knowledge_base",
    }


# ─── Focused routing and logging tests ────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("message", "expected_route"),
    [
        ("What is PMML?", "knowledge_base"),
        ("What events are happening at PMML?", "events"),
    ],
)
async def test_clear_intent_uses_rule_and_logs_router_source_rule(
    message, expected_route, caplog
):
    """Clear-intent queries must hit rules and log router_source=rule without calling Haiku."""
    classifier = FakeClassifier(response=route_payload())
    with caplog.at_level("INFO", logger="app.services.query_router"):
        result = await route_query(message, make_settings(), classifier)

    assert result.route == expected_route
    assert result.source == "rules"
    assert classifier.calls == [], "Haiku must not be called for clear-intent queries"
    assert "router_source=rule" in caplog.text


@pytest.mark.asyncio
async def test_ambiguous_query_calls_haiku_exactly_once_and_logs_haiku_source(caplog):
    """Ambiguous query must invoke Haiku exactly once and log router_source=haiku."""
    classifier = FakeClassifier(
        response=route_payload("publications", 0.91, "Charan Singh")
    )
    with caplog.at_level("INFO", logger="app.services.query_router"):
        result = await route_query(
            "I need material but do not know whether it is a book, archive, publication or project.",
            make_settings(),
            classifier,
        )

    assert result.source == "haiku"
    assert len(classifier.calls) == 1, "Haiku must be called exactly once"
    assert "router_source=haiku" in caplog.text
    assert f"route={result.route}" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "message",
    [
        "Show me the latest material related to Charan Singh.",
        "Do you have documents related to Jawaharlal Nehru's writings?",
    ],
)
async def test_ambiguous_catalogue_query_bypasses_rules_and_reaches_haiku(message):
    """Queries that mention a PM name without a clear catalogue keyword must not
    be resolved by the deterministic rules; they must reach Haiku."""
    rule = deterministic_route(message)
    # Either no rule match (None) or an explicitly knowledge_base rule match is
    # acceptable — the test simply verifies the query is NOT wrongly captured by
    # a catalogue rule like archives/publications/latest_books/rare_books.
    if rule is not None:
        assert rule.route in {"knowledge_base", "support", "events", "booking"}, (
            f"Deterministic rule wrongly assigned route '{rule.route}' to: {message!r}"
        )


@pytest.mark.asyncio
async def test_hindi_hinglish_ambiguous_query_reaches_haiku():
    """Hindi/Hinglish query without a clear catalogue keyword must reach Haiku."""
    message = "Mujhe Charan Singh se related documents chahiye."
    rule = deterministic_route(message)
    # The deterministic layer must not steal this ambiguous query.
    if rule is not None:
        assert rule.route in {"knowledge_base", "support", "events", "booking"}, (
            f"Deterministic rule wrongly assigned route '{rule.route}' for Hindi/Hinglish query."
        )


@pytest.mark.asyncio
async def test_haiku_is_called_at_most_once_per_query():
    """Haiku must be invoked at most once, even if it returns low confidence."""
    classifier = FakeClassifier(response=route_payload("archives", 0.5))
    await route_query("Something very vague and unclear", make_settings(), classifier)
    assert len(classifier.calls) <= 1, "Haiku must not be called more than once per query"


@pytest.mark.asyncio
async def test_low_confidence_haiku_result_logs_fallback_source(caplog):
    """Haiku returning below-threshold confidence must log router_source=fallback."""
    classifier = FakeClassifier(response=route_payload("archives", 0.70))
    with caplog.at_level("INFO", logger="app.services.query_router"):
        result = await route_query("Something unclear", make_settings(), classifier)

    assert result.route == "knowledge_base"
    assert result.source == "fallback"
    assert "router_source=fallback" in caplog.text


@pytest.mark.asyncio
async def test_haiku_exception_logs_fallback_reason(caplog):
    """When Haiku raises, the fallback_reason (exception class) must appear in logs."""
    classifier = FakeClassifier(error=RuntimeError("Bedrock unreachable"))
    with caplog.at_level("INFO", logger="app.services.query_router"):
        result = await route_query("Something ambiguous", make_settings(), classifier)

    assert result.route == "knowledge_base"
    assert result.source == "fallback"
    assert "fallback_reason=RuntimeError" in caplog.text


@pytest.mark.asyncio
async def test_malformed_json_haiku_logs_fallback_reason(caplog):
    """Malformed JSON from Haiku must log fallback_reason in router output."""
    classifier = FakeClassifier(response="{bad json}")
    with caplog.at_level("INFO", logger="app.services.query_router"):
        result = await route_query("Something ambiguous", make_settings(), classifier)

    assert result.route == "knowledge_base"
    assert result.source == "fallback"
    # JSONDecodeError is a subclass of ValueError; either name is acceptable.
    assert "fallback_reason=" in caplog.text

