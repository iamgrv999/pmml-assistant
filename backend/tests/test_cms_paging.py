"""Regression tests for the staging reports of 27 Oct 2026: CMS counts, news search and
items beyond the first page of a listing."""

import httpx
import pytest

from app.config import Settings
from app.services.query_router import RouteDecision, deterministic_route, route_query
from app.tools.cms_catalog_tool import execute_cms_tool, requested_site_pages
from app.tools.pmml_api_client import PMMLApiClient


def make_settings(**overrides):
    values = {"AI_PROVIDER": "mock", "_env_file": None}
    values.update(overrides)
    return Settings(**values)


def cms_client(handler):
    return PMMLApiClient(
        base_url="https://admin.pmml.gov.in/api", transport=httpx.MockTransport(handler)
    )


def paged_handler(path, key, rows, *, per_page=100, wrap=True, searchable=True):
    """A fake CMS list endpoint with real pagination and title search."""
    calls = []

    def handler(request: httpx.Request):
        params = dict(request.url.params)
        calls.append(params)
        if request.url.path != f"/api{path}":
            return httpx.Response(404, json={"status": False})
        matched = rows
        if searchable and params.get("search"):
            matched = [row for row in rows if params["search"] in row["title"]]
        size = min(int(params.get("per_page", 10)), per_page)
        page = int(params.get("page", 1))
        last_page = max(1, -(-len(matched) // size))
        pagination = {
            "current_page": page,
            "per_page": size,
            "total": len(matched),
            "last_page": last_page,
        }
        data = matched[(page - 1) * size : page * size]
        if wrap:
            body = {"status": True, "data": {key: data, "pagination": pagination}}
        else:
            body = {"status": True, "data": data, "pagination": pagination}
        return httpx.Response(200, json=body)

    return calls, handler


ORAL_HISTORY = [
    {
        "id": n,
        "title": f"Transcript {n:03d}",
        "file": f"https://admin.pmml.gov.in/uploads/cms/catalogue/oh-{n}.pdf",
    }
    for n in range(963, 0, -1)
]


# ─── Counts ─────────────────────────────────────────────────────────────────


def test_count_question_naming_a_section_is_routed_without_haiku():
    decision = deterministic_route("Oral History Transcripts kul kitna data h")

    assert decision is not None
    assert decision.route == "catalogue"
    assert decision.filters == {"section": "oral-history-transcripts"}
    assert decision.search is None
    assert decision.needs_kb is False


@pytest.mark.asyncio
async def test_count_answer_gets_the_cms_total_not_the_rows_shown():
    calls, handler = paged_handler(
        "/cms/catalogue/oral-history-transcripts", "collections", ORAL_HISTORY
    )

    execution = await execute_cms_tool(
        RouteDecision(
            "catalogue", 0.9, "Oral History Transcripts",
            {"section": "oral-history-transcripts"}, "haiku",
        ),
        "Oral History Transcripts kul kitna data h",
        make_settings(),
        cms_client(handler),
    )

    assert execution.outcome == "ok"
    assert "LISTING TOTALS" in execution.context
    assert "Oral History Transcripts: 963" in execution.context
    # The section name is not a search: nothing was filtered and only page 1 was read.
    assert all("search" not in params for params in calls)
    assert len(calls) == 1


# ─── News search ────────────────────────────────────────────────────────────


NEWS = [
    {
        "id": n,
        "title": f"PMML news item {n}",
        "type": "Sangrahalaya",
        "published_at": "2026-01-01T00:00:00.000000Z",
        "url": None,
    }
    for n in range(250, 0, -1)
]
NEWS.insert(
    230,
    {
        "id": 999,
        "title": "Where History Finds A New Voice",
        "type": "Sangrahalaya",
        "published_at": "2025-02-11T00:00:00.000000Z",
        "url": "https://www.thehindu.com/news/cities/Delhi/where-history-finds-a-new-voice/",
    },
)


@pytest.mark.asyncio
async def test_old_news_item_is_found_by_cms_search_and_keeps_its_newspaper_link():
    calls, handler = paged_handler("/cms/news", "news", NEWS)

    execution = await execute_cms_tool(
        RouteDecision("news", 0.9, "Where History Finds A New Voice", {}, "haiku"),
        "Where History Finds A New Voice kya ye PMML In News m uplabdh h",
        make_settings(),
        cms_client(handler),
    )

    assert calls[0]["search"] == "Where History Finds A New Voice"
    assert execution.outcome == "ok"
    assert execution.records[0]["title"] == "Where History Finds A New Voice"
    assert execution.action == (
        "Open Where History Finds A New Voice",
        "https://www.thehindu.com/news/cities/Delhi/where-history-finds-a-new-voice/",
    )


@pytest.mark.asyncio
async def test_news_title_worded_differently_is_found_by_reading_every_page():
    # The CMS search misses (the user's wording differs), so every page is read.
    calls, handler = paged_handler("/cms/news", "news", NEWS)

    execution = await execute_cms_tool(
        RouteDecision("news", 0.9, "article history voice", {}, "haiku"),
        "history voice wala article",
        make_settings(),
        cms_client(handler),
    )

    assert execution.outcome == "ok"
    assert execution.records[0]["title"] == "Where History Finds A New Voice"
    assert {params.get("page", "1") for params in calls if "search" not in params} == {
        "1", "2", "3",
    }


@pytest.mark.asyncio
async def test_news_links_must_still_be_plain_https():
    rows = [
        {"id": 1, "title": "Bad link story", "url": "javascript:alert(1)"},
        {"id": 2, "title": "Bad port story", "url": "https://example.com:8443/x"},
    ]
    _, handler = paged_handler("/cms/news", "news", rows)

    execution = await execute_cms_tool(
        RouteDecision("news", 0.9, "story", {}, "haiku"),
        "story news",
        make_settings(),
        cms_client(handler),
    )

    assert all("url" not in row for row in execution.records)
    assert execution.action is None


# ─── Website pages ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("message", "pages"),
    [
        ("rare books page 8 par kya hai", [8]),
        ("8-9th page m jo file hai uska link do", [8, 9]),
        ("Page no. 3 of oral history", [3]),
        ("पेज 4 पर कौन सी किताब है", [4]),
        ("3rd page", [3]),
        ("page 2 to 20", [2, 3, 4]),
        ("Nehru papers", []),
        ("1964 ke documents", []),
    ],
)
def test_requested_site_pages(message, pages):
    assert requested_site_pages(message) == pages


@pytest.mark.asyncio
async def test_page_question_returns_the_rows_on_that_website_page():
    _, handler = paged_handler(
        "/cms/catalogue/oral-history-transcripts", "collections", ORAL_HISTORY
    )

    execution = await execute_cms_tool(
        RouteDecision("catalogue", 0.9, None, {"section": "oral-history-transcripts"}, "haiku"),
        "oral history transcripts 8-9th page m kya hai",
        make_settings(),
        cms_client(handler),
    )

    assert execution.outcome == "ok"
    # Website shows 10 per page, newest first: page 8 is rows 71-80, page 9 rows 81-90.
    titles = [row["title"] for row in execution.records]
    assert titles[0] == "Transcript 893"
    assert titles[-1] == "Transcript 874"
    assert len(titles) == 20
    assert {row["websitePage"] for row in execution.records} == {8, 9}
    assert "page(s) 8, 9" in execution.context


@pytest.mark.asyncio
async def test_page_question_with_a_named_file_buttons_that_file():
    _, handler = paged_handler(
        "/cms/catalogue/oral-history-transcripts", "collections", ORAL_HISTORY
    )

    execution = await execute_cms_tool(
        RouteDecision(
            "catalogue", 0.9, "Transcript 885", {"section": "oral-history-transcripts"}, "haiku"
        ),
        "page 8 par Transcript 885 ka link do",
        make_settings(),
        cms_client(handler),
    )

    assert execution.action == (
        "Open Transcript 885",
        "https://admin.pmml.gov.in/uploads/cms/catalogue/oh-885.pdf",
    )


@pytest.mark.asyncio
async def test_item_beyond_the_first_cms_page_is_found_by_search():
    calls, handler = paged_handler(
        "/cms/catalogue/oral-history-transcripts", "collections", ORAL_HISTORY
    )

    execution = await execute_cms_tool(
        RouteDecision(
            "catalogue", 0.9, "Transcript 012", {"section": "oral-history-transcripts"}, "haiku"
        ),
        "Transcript 012 ka link",
        make_settings(),
        cms_client(handler),
    )

    assert calls[0]["search"] == "Transcript 012"
    assert execution.records[0]["title"] == "Transcript 012"


@pytest.mark.asyncio
async def test_catalogue_search_retries_lower_case_for_the_case_sensitive_cms():
    rows = [{"id": 1, "title": "papers of shri jayaprakash narayan", "file": None}]
    calls, handler = paged_handler(
        "/cms/catalogue/individual-collections", "collections", rows
    )

    execution = await execute_cms_tool(
        RouteDecision(
            "catalogue", 0.9, "Jayaprakash", {"section": "individual-collections"}, "haiku"
        ),
        "Jayaprakash papers",
        make_settings(),
        cms_client(handler),
    )

    assert [params.get("search") for params in calls] == ["Jayaprakash", "jayaprakash"]
    assert execution.records[0]["title"] == "papers of shri jayaprakash narayan"


@pytest.mark.asyncio
async def test_rare_books_page_uses_the_library_list_shape():
    books = [
        {"id": n, "title": f"Rare book {n}", "published_year": str(1800 + n), "file": None}
        for n in range(1, 31)
    ]
    _, handler = paged_handler("/cms/library/rare-books", None, books, wrap=False)

    execution = await execute_cms_tool(
        RouteDecision("rare_books", 0.9, None, {}, "haiku"),
        "rare books page 2",
        make_settings(),
        cms_client(handler),
    )

    # The website lists rare books newest year first: page 2 is books 20 down to 11.
    assert [row["title"] for row in execution.records][:2] == ["Rare book 20", "Rare book 19"]
    assert "Rare Books: 30" in execution.context


# ─── Router fallback ────────────────────────────────────────────────────────


class FlakyClassifier:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    async def classify(self, message, settings):
        self.calls += 1
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


@pytest.mark.asyncio
async def test_router_retries_once_after_a_timeout():
    classifier = FlakyClassifier(
        [
            TimeoutError(),
            {
                "route": "news",
                "confidence": 0.9,
                "search": "Where History Finds A New Voice",
                "filters": {},
            },
        ]
    )

    decision = await route_query(
        "Where History Finds A New Voice kya ye PMML In News m uplabdh h",
        make_settings(),
        classifier,
    )

    assert classifier.calls == 2
    assert decision.route == "news"
    assert decision.source == "haiku"


@pytest.mark.asyncio
async def test_router_failure_on_a_named_section_uses_that_section_not_the_kb():
    classifier = FlakyClassifier([TimeoutError(), TimeoutError()])

    decision = await route_query(
        "'Where History Finds A New Voice' kya ye PMML In News m uplabdh h",
        make_settings(),
        classifier,
    )

    assert decision.route == "news"
    assert decision.source == "hint"
    assert decision.search == "Where History Finds A New Voice"


@pytest.mark.asyncio
async def test_low_confidence_on_a_named_section_uses_that_section():
    classifier = FlakyClassifier(
        [{"route": "news", "confidence": 0.6, "search": None, "filters": {}}]
    )

    decision = await route_query("fellowship ke documents dikhao", make_settings(), classifier)

    assert classifier.calls == 1
    assert decision.route == "fellowships"
    assert decision.source == "hint"


# ─── SMTP settings ──────────────────────────────────────────────────────────


def test_smtp_settings_accept_the_env_template_names():
    settings = Settings(
        _env_file=None,
        SMTP_USERNAME="mailer",
        SUPPORT_EMAIL_FROM="noreply@pmml.gov.in",
        SUPPORT_EMAIL_TO="support@pmml.gov.in",
    )

    assert settings.SMTP_USER == "mailer"
    assert settings.SMTP_FROM_EMAIL == "noreply@pmml.gov.in"
    assert settings.SUPPORT_TEAM_EMAIL == "support@pmml.gov.in"


@pytest.mark.asyncio
@pytest.mark.parametrize(("port", "use_tls", "start_tls"), [(587, False, True), (465, True, False)])
async def test_smtp_uses_starttls_on_587_and_implicit_tls_on_465(
    monkeypatch, port, use_tls, start_tls
):
    from types import SimpleNamespace

    from app.services import notification_service

    sent = {}

    async def fake_send(message, **kwargs):
        sent.update(kwargs)

    monkeypatch.setattr(notification_service.aiosmtplib, "send", fake_send)
    settings = Settings(
        _env_file=None, SMTP_HOST="smtp.example.com", SMTP_PORT=port,
        SMTP_FROM_EMAIL="a@example.com", SUPPORT_TEAM_EMAIL="b@example.com",
    )
    escalation = SimpleNamespace(
        public_escalation_id="E1", subject="Help", contact_email=None, contact_phone=None,
        category="general", description="text",
    )

    await notification_service.SMTPNotificationProvider(settings).notify(escalation, None)

    assert (sent["use_tls"], sent["start_tls"]) == (use_tls, start_tls)


@pytest.mark.asyncio
async def test_context_tells_the_model_about_the_document_button():
    _, handler = paged_handler("/cms/news", "news", NEWS)

    execution = await execute_cms_tool(
        RouteDecision("news", 0.9, "Where History Finds A New Voice", {}, "haiku"),
        "Where History Finds A New Voice kya ye PMML In News m uplabdh h",
        make_settings(),
        cms_client(handler),
    )

    assert 'button "Open Where History Finds A New Voice"' in execution.context
    assert "do not say you cannot share links" in execution.context
