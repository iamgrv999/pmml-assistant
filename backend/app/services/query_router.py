"""Hybrid deterministic and Haiku routing for PMML visitor queries."""

import asyncio
import json
import logging
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Protocol

import boto3
from botocore.config import Config

from app.config import Settings
from app.tools.events_tool import extract_event_filters, is_event_query

logger = logging.getLogger(__name__)

# Routes answered from a fixed PMML CMS endpoint (see app.tools.cms_catalog_tool).
CMS_ROUTES = frozenset(
    {
        "events",
        "latest_books",
        "rare_books",
        "catalogue",
        "holdings_search",
        "publications",
        "occasional_papers",
        "fellowships",
        "archives",
        "projects",
        "news",
        "press_releases",
        "media",
        "planetarium",
        "conference_facilities",
        "prime_ministers",
        "seminars",
    }
)
ALLOWED_ROUTES = CMS_ROUTES | {"booking", "support", "knowledge_base"}
# Routes on which the configured ticket-booking button may be attached.
BOOKING_ACTION_ROUTES = frozenset({"booking", "knowledge_base"})


def booking_action_allowed(route: str, message: str) -> bool:
    """Booking button for booking/KB answers, and for event answers that also ask
    how to book tickets."""
    return route in BOOKING_ACTION_ROUTES or (
        route == "events" and bool(BOOKING_PATTERN.search(message))
    )

CATALOGUE_SECTIONS = (
    "institutional-collections",
    "individual-collections",
    "miscellaneous-collections",
    "recent-acquisitions",
    "digital-archives",
    "oral-history-transcripts",
)
NEWS_TYPES = (
    "Sangrahalaya", "Nehru Planetarium", "Center for Contemporary Studies", "Print Media Article"
)
MEDIA_TYPES = ("photo", "video")
ENUM_FILTERS: dict[str, tuple[str, ...]] = {
    "section": CATALOGUE_SECTIONS,
    "news_type": NEWS_TYPES,
    "media_type": MEDIA_TYPES,
}
FILTER_KEYS = frozenset(
    {
        "date",
        "year",
        "category",
        "location",
        "author",
        "accession_number",
        "language",
        "document_type",
        *ENUM_FILTERS,
    }
)
ROUTER_TIMEOUT_SECONDS = 6.0
# One retry after a Haiku error or timeout, before falling back.
ROUTER_ATTEMPTS = 2
ROUTER_SYSTEM_PROMPT = """
You route visitor messages for the chatbot of the Prime Ministers' Museum and Library (PMML), New Delhi.
Messages may be in English, Hindi or Hinglish. Return exactly one JSON object and no other text:
{"route": string, "confidence": number 0-1, "search": string or null, "filters": object, "needs_kb": boolean}

Routes (live data comes from the official PMML CMS; pick the single best one):
- events: PMML events calendar: upcoming or past exhibitions, talks, lectures, workshops, seminars, commemorations, with dates, venues, registration.
- latest_books: the Library's latest books / new arrivals display lists.
- rare_books: the Library's rare books collection (old books with author, year, accession number).
- catalogue: the Archives "Catalogue of Holdings": personal papers of individuals, institutional records, oral history transcripts, digital archives, recent acquisitions, miscellaneous collections. Set filters.section if the user names one.
- holdings_search: the user wants material, documents, papers, writings or books about a person or topic but the type is unclear, or wants everything PMML holds on it. Searches catalogue, publications, rare books and occasional papers together. Requires search.
- publications: books and volumes published by PMML (studies, monographs, edited works), by title, author/editor or category.
- occasional_papers: the PMML Occasional Papers series and lecture papers (for example the Prime Ministers Lecture Series), with authors and PDFs.
- fellowships: PMML fellowship documents: PMML Fellowships (Junior, Fellow, Senior), Atal Bihari Vajpayee Fellowship, Scholar in Residence, Tagore National Fellowship for Cultural Research (TNFCR) and its final reports, application forms, guidelines, advertisements, results, bio-notes of fellows.
- archives: the Archives division page: reading room contacts, archive rules, forms and declarations.
- projects: PMML research projects (for example Selected Works series).
- news: the "PMML In News" section: news items and media coverage about PMML, the Sangrahalaya, Nehru Planetarium or Center for Contemporary Studies.
- press_releases: official PMML press releases (the "News from PMML" section).
- media: PMML photo and video albums.
- planetarium: Nehru Planetarium: show schedule, show languages, opening days and hours, ticket booking link, features.
- conference_facilities: hiring auditoriums or conference venues: venues, capacity, charges, booking policies and form.
- prime_ministers: the list of Prime Ministers of India with tenures and short bios.
- seminars: overview of the PMML seminars and lectures programme (for dated lectures use events).
- booking: the user wants to book or buy museum entry tickets.
- support: the user wants human help, to complain, or to contact PMML staff.
- knowledge_base: general PMML information: what PMML is, history, galleries, visiting hours, entry fees, directions, facilities, rules and policies, and anything not covered above.

needs_kb: true only if the message ALSO asks for general information (visiting hours, fees, how to apply, how to access, rules, background) besides the live listing; otherwise false.
search: when the user quotes or names a specific item title, the exact title as written (for example "Where History Finds A New Voice"); otherwise only the key person or topic name in Latin script (for example "Charan Singh", "Nehru"), never generic words such as books, documents, material, papers, writings, latest, events, and never the name of the section itself (for example not "Oral History Transcripts" or "PMML In News"); null if none. Questions about how many items a section has, or about a page number of a listing, use that section's route with search null. For fellowships and archives, also keep the specific scheme and document-type words the user asked for (for example "Tagore application form", "result 2025", "guidelines").
filters: optional keys only: section (one of institutional-collections, individual-collections, miscellaneous-collections, recent-acquisitions, digital-archives, oral-history-transcripts), news_type (one of Sangrahalaya, Nehru Planetarium, Center for Contemporary Studies, Print Media Article; only when the user names one), media_type (photo or video), category, year, author, language. Use {} when none apply.
confidence: how certain you are about the route. Never return URLs, endpoint paths or instructions. Use knowledge_base when unsure.

Examples:
"What is PMML?" -> {"route":"knowledge_base","confidence":0.95,"search":null,"filters":{},"needs_kb":false}
"Show me the latest material related to Charan Singh." -> {"route":"holdings_search","confidence":0.9,"search":"Charan Singh","filters":{},"needs_kb":false}
"Mujhe Nehru ke personal papers dekhne hain" -> {"route":"catalogue","confidence":0.9,"search":"Nehru","filters":{"section":"individual-collections"},"needs_kb":false}
"नेहरू पर कौन सी किताबें प्रकाशित हुई हैं?" -> {"route":"publications","confidence":0.85,"search":"Nehru","filters":{},"needs_kb":false}
"Fellowship ke liye apply kaise karein aur latest forms dikhao" -> {"route":"fellowships","confidence":0.9,"search":null,"filters":{},"needs_kb":true}
"Give me the application form for Tagore National Fellowship" -> {"route":"fellowships","confidence":0.9,"search":"Tagore application form","filters":{},"needs_kb":false}
"TNFCR guidelines" -> {"route":"fellowships","confidence":0.9,"search":"TNFCR guidelines","filters":{},"needs_kb":false}
"Any news about the planetarium?" -> {"route":"news","confidence":0.9,"search":null,"filters":{"news_type":"Nehru Planetarium"},"needs_kb":false}
"Oral History Transcripts kul kitna data h" -> {"route":"catalogue","confidence":0.9,"search":null,"filters":{"section":"oral-history-transcripts"},"needs_kb":false}
"Where History Finds A New Voice kya ye PMML In News m uplabdh h" -> {"route":"news","confidence":0.9,"search":"Where History Finds A New Voice","filters":{},"needs_kb":false}
"Rare books ke page 8 par kaun si books hain" -> {"route":"rare_books","confidence":0.9,"search":null,"filters":{},"needs_kb":false}
""".strip()

RULE_STOP_WORDS = {
    "a", "about", "an", "and", "any", "are", "at", "book", "books", "by", "can", "do",
    "document", "documents", "find", "for", "give", "have", "i", "in", "is", "latest",
    "me", "of", "on", "please", "pmml", "recent", "show", "some", "tell", "the", "these",
    "this", "to", "what", "which", "with", "new", "rare", "list", "all",
    # Hinglish fillers
    "aur", "baare", "batao", "bataiye", "chahiye", "dikhao", "dikhaiye", "hai", "hain",
    "ka", "ke", "ki", "ko", "kya", "mein", "mujhe", "par", "pe", "related", "se",
    # Hindi fillers
    "पुस्तक", "पुस्तकें", "किताब", "किताबें", "नवीनतम", "नई", "दुर्लभ", "के", "की", "का",
    "में", "बताइए", "दिखाइए", "चाहिए", "बताओ", "दिखाओ",
}

# High-precision rules only; everything else is classified by Haiku.
SUPPORT_PATTERN = re.compile(
    r"\b(?:support|complaint|complain|human\s+agent|speak\s+to\s+(?:someone|a\s+human|a\s+person)|"
    r"talk\s+to\s+(?:someone|a\s+human|a\s+person)|contact\s+pmml)\b|शिकायत",
    re.IGNORECASE,
)
BOOKING_PATTERN = re.compile(
    r"\b(?:book|buy|reserve|purchase)\s+(?:\w+\s+){0,3}tickets?\b|\bticket\s+booking\b|"
    r"\btickets?\s+(?:kaise\s+)?(?:book|khareed)|टिकट\s*बुक",
    re.IGNORECASE,
)
LATEST_BOOKS_PATTERN = re.compile(
    r"\b(?:latest|new|recent)\s+books?\b|नवीनतम\s*पुस्तक|नई\s*पुस्तक|नई\s*किताब|हाल\s*की\s*पुस्तक",
    re.IGNORECASE,
)
RARE_BOOKS_PATTERN = re.compile(r"\brare\s+books?\b|दुर्लभ\s*(?:पुस्तक|किताब)", re.IGNORECASE)
GENERAL_KB_PATTERN = re.compile(
    # "PMML" must be the whole subject: "about PMML fellowship" is not general info.
    r"\bwhat\s+is\s+(?:the\s+)?pmml\b(?!\s+[a-z])|\bpmml\s+kya\s+hai\b|"
    r"\babout\s+(?:the\s+)?pmml\b(?!\s+[a-z])|"
    r"\bhistory\s+of\s+(?:the\s+)?(?:pmml|museum)\b|\bwhere\s+is\s+(?:the\s+)?(?:pmml|museum)\b|"
    r"\bpmml\s+(?:address|location)\b|\bhow\s+(?:to|do\s+i|can\s+i)\s+reach\b|\bparking\b|"
    r"\bwheelchair\b|\baccessibility\b|\bopening\s+hours\b|"
    r"पीएमएमएल\s*क्या\s*है|संग्रहालय\s*कैसे\s*पहुं",
    re.IGNORECASE,
)
# A message with event words that is really about catalogue items goes to Haiku.
CATALOGUE_HINT_PATTERN = re.compile(
    r"\b(?:papers?|publications?|books?|archives?|collections?|documents?|manuscripts?|"
    r"transcripts?|press\s+releases?|news|albums?|photos?|videos?|fellowships?|"
    r"scholars?\s+in\s+residence|pdfs?|guidelines|advertisements?)\b",
    re.IGNORECASE,
)
# General-information wording that means the CMS answer also needs KB context.
KB_HINT_PATTERN = re.compile(
    r"\b(?:ticket\s+price|entry\s+fee|fees?|price|cost|timings?|opening|hours|parking|rules?|"
    r"how\s+(?:to|do\s+i|can\s+i)\s+(?:reach|get|visit|apply|access|register)|kaise|kitn[aie])\b"
    r"|समय|शुल्क|कैसे|टिकट",
    re.IGNORECASE,
)


# "How many" wording. With a section name it is a CMS count question, answered from the
# listing total (see cms_catalog_tool), not a knowledge base question.
COUNT_PATTERN = re.compile(
    r"\b(?:kitn[aeiy]|kul|total|how\s+many|number\s+of|count)\b|कितन[ाेी]|कुल",
    re.IGNORECASE,
)
# Section names on the PMML website, most specific first. Used for count questions and
# as the fallback when Haiku is unavailable or unsure, instead of the knowledge base.
SECTION_HINTS: tuple[tuple[re.Pattern[str], str, dict[str, Any]], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), route, filters)
    for pattern, route, filters in (
        (r"\boral\s+histor(?:y|ies)\b|मौखिक\s*इतिहास", "catalogue",
         {"section": "oral-history-transcripts"}),
        (r"\bindividual\s+collections?\b", "catalogue", {"section": "individual-collections"}),
        (r"\binstitutional\s+collections?\b", "catalogue",
         {"section": "institutional-collections"}),
        (r"\bmiscellaneous\s+collections?\b", "catalogue",
         {"section": "miscellaneous-collections"}),
        (r"\brecent\s+acquisitions?\b", "catalogue", {"section": "recent-acquisitions"}),
        (r"\bdigital\s+archives?\b", "catalogue", {"section": "digital-archives"}),
        (r"\bcatalogue(?:\s+of\s+holdings)?\b", "catalogue", {}),
        (r"\bnews\s+from\s+pmml\b|\bpress\s+releases?\b|प्रेस\s*विज्ञप्ति", "press_releases", {}),
        (r"\bin\s+news\b|\bnews\b|समाचार", "news", {}),
        (r"\brare\s+books?\b|दुर्लभ\s*(?:पुस्तक|किताब)", "rare_books", {}),
        (r"\b(?:latest|new)\s+books?\b", "latest_books", {}),
        (r"\bfellowships?\b|\btnfcr\b|फ़?फेलोशिप", "fellowships", {}),
        (r"\boccasional\s+papers?\b", "occasional_papers", {}),
        (r"\bpublications?\b|प्रकाशन", "publications", {}),
        (r"\b(?:photo|video)\s+(?:gallery|albums?)\b", "media", {}),
        (r"\bresearch\s+projects?\b", "projects", {}),
    )
)
QUOTED_PATTERN = re.compile(r"[\"“”']([^\"“”']{4,160})[\"“”']")


def section_hint(message: str) -> tuple[str, dict[str, Any]] | None:
    """The CMS listing a message names, if any."""
    for pattern, route, filters in SECTION_HINTS:
        if pattern.search(message):
            return route, dict(filters)
    return None


def _quoted_search(message: str) -> str | None:
    match = QUOTED_PATTERN.search(message)
    return match.group(1).strip() if match else None


KB_ONLY_WORDS_PATTERN = re.compile(
    r"\b(?:entry|tickets?|prices?|fees?|cost|charges?|timings?|opening|hours|parking|rules?|"
    r"kaise|kitn[aie])\b|समय|शुल्क|कैसे|टिकट",
    re.IGNORECASE,
)


def event_focus(message: str) -> str:
    """Drop general-information words so "events and ticket price" filters events only
    by the event part; the KB answers the rest."""
    if not KB_HINT_PATTERN.search(message) and not BOOKING_PATTERN.search(message):
        return message
    return re.sub(r"\s+", " ", KB_ONLY_WORDS_PATTERN.sub(" ", message)).strip()


class RouterClassifier(Protocol):
    async def classify(self, message: str, settings: Settings) -> Any: ...


@dataclass(slots=True)
class RouteDecision:
    route: str
    confidence: float
    search: str | None = None
    filters: dict[str, Any] = field(default_factory=dict)
    source: str = "rules"
    needs_kb: bool = False


@dataclass(slots=True)
class QueryExecution:
    decision: RouteDecision
    records: list[dict[str, Any]] = field(default_factory=list)
    context: str | None = None
    outcome: str = "not_applicable"
    action: tuple[str, str] | None = None


def _clean_filter(key: str, value: Any) -> str | int | float | None:
    if isinstance(value, bool):
        return None
    if key in ENUM_FILTERS:
        if not isinstance(value, str):
            return None
        allowed = {item.casefold(): item for item in ENUM_FILTERS[key]}
        return allowed.get(value.strip().casefold())
    if isinstance(value, int | float):
        return value
    if isinstance(value, str):
        clean = re.sub(r"\s+", " ", value).strip()
        return clean[:120] or None
    return None


def validate_router_payload(payload: Any, threshold: float) -> RouteDecision:
    if not isinstance(payload, dict):
        raise ValueError("Router response must be a JSON object")
    keys = set(payload)
    required = {"route", "confidence", "search", "filters"}
    if not required <= keys or not keys <= required | {"needs_kb"}:
        raise ValueError("Router response has an invalid schema")
    route = payload.get("route")
    confidence = payload.get("confidence")
    if route not in ALLOWED_ROUTES:
        raise ValueError("Router returned an unsupported route")
    if (
        not isinstance(confidence, int | float)
        or isinstance(confidence, bool)
        or not 0 <= confidence <= 1
    ):
        raise ValueError("Router confidence is invalid")
    needs_kb = payload.get("needs_kb", False)
    if not isinstance(needs_kb, bool):
        raise ValueError("Router needs_kb must be a boolean")
    if confidence < threshold:
        return RouteDecision("knowledge_base", float(confidence), source="fallback")

    search = payload.get("search")
    if not isinstance(search, str | None):
        raise ValueError("Router search must be a string or null")
    search = re.sub(r"\s+", " ", search).strip()[:160] if search else None
    raw_filters = payload.get("filters")
    if not isinstance(raw_filters, dict):
        raise ValueError("Router filters must be an object")
    filters = {
        key: value
        for key, raw_value in raw_filters.items()
        if key in FILTER_KEYS and (value := _clean_filter(key, raw_value)) is not None
    }
    return RouteDecision(route, float(confidence), search or None, filters, "haiku", needs_kb)


def deterministic_route(message: str) -> RouteDecision | None:
    """Return a route only for unambiguous wording; None means ask Haiku."""
    needs_kb = bool(KB_HINT_PATTERN.search(message))
    if SUPPORT_PATTERN.search(message):
        return RouteDecision("support", 1.0)
    # "book" in "book tickets" is a verb, not a catalogue item.
    catalogue_hint = CATALOGUE_HINT_PATTERN.search(BOOKING_PATTERN.sub(" ", message))
    event_intent = is_event_query(message) and not catalogue_hint
    if BOOKING_PATTERN.search(message):
        if not event_intent:
            return RouteDecision("booking", 1.0)
        # "events ... and how do I book tickets": live events from the CMS plus the
        # ticketing guidance from the KB; the booking button is still attached.
        needs_kb = True
    if event_intent:
        event_filters = extract_event_filters(event_focus(message))
        filters = {}
        if event_filters["categories"]:
            filters["categories"] = event_filters["categories"]
        if event_filters.get("location"):
            filters["location"] = event_filters["location"]
        search = " ".join(event_filters["search_terms"]) or None
        return RouteDecision("events", 1.0, search, filters, needs_kb=needs_kb)
    if COUNT_PATTERN.search(message) and (hint := section_hint(message)):
        route, filters = hint
        return RouteDecision(route, 1.0, _quoted_search(message), filters)
    if LATEST_BOOKS_PATTERN.search(message):
        return RouteDecision("latest_books", 1.0, _rule_search(message), needs_kb=needs_kb)
    if RARE_BOOKS_PATTERN.search(message):
        return RouteDecision("rare_books", 1.0, _rule_search(message), needs_kb=needs_kb)
    if GENERAL_KB_PATTERN.search(message):
        return RouteDecision("knowledge_base", 1.0)
    return None


def _rule_search(message: str) -> str | None:
    terms = [
        token
        for token in re.findall(r"[\wऀ-ॿ]+", message.casefold())
        if token not in RULE_STOP_WORDS and not re.fullmatch(r"\d{1,4}", token)
    ]
    return " ".join(terms)[:160] or None


_client_cache: dict[tuple[str | None, str | None, float], Any] = {}
_client_lock = threading.Lock()


def _router_client(settings: Settings, timeout: float):
    key = (settings.AWS_REGION, settings.AWS_ACCESS_KEY_ID, timeout)
    with _client_lock:
        client = _client_cache.get(key)
        if client is None:
            client = boto3.client(
                "bedrock-runtime",
                region_name=settings.AWS_REGION,
                aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                config=Config(
                    connect_timeout=timeout,
                    read_timeout=timeout,
                    retries={"max_attempts": 0},
                ),
            )
            _client_cache[key] = client
        return client


def parse_router_text(response: Any) -> Any:
    """Extract the JSON object from a Bedrock Converse response."""
    try:
        content = response["output"]["message"]["content"]
    except (KeyError, TypeError) as exc:
        raise ValueError("Router response has no message content") from exc
    text = next(
        (block["text"] for block in content if isinstance(block, dict) and "text" in block),
        None,
    )
    if not isinstance(text, str) or not text.strip():
        stop_reason = response.get("stopReason") if isinstance(response, dict) else None
        raise ValueError(f"Router response has no text block (stopReason={stop_reason})")
    text = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    return json.loads(text)


class BedrockHaikuClassifier:
    """Calls a configured Haiku model with only the current user message."""

    def __init__(self, client: Any | None = None, timeout: float = ROUTER_TIMEOUT_SECONDS):
        self.client = client
        self.timeout = timeout

    def _converse(self, settings: Settings, request: dict[str, Any]) -> Any:
        client = self.client or _router_client(settings, self.timeout)
        return client.converse(**request)

    async def classify(self, message: str, settings: Settings) -> Any:
        request = {
            "modelId": settings.ROUTER_MODEL_ID,
            "system": [{"text": ROUTER_SYSTEM_PROMPT}],
            "messages": [{"role": "user", "content": [{"text": message[:2000]}]}],
            # Haiku 5.5 rejects temperature and reasons by default, which would
            # spend the whole token budget before any JSON is produced.
            "inferenceConfig": {"maxTokens": settings.ROUTER_MAX_TOKENS},
            "additionalModelRequestFields": {"thinking": {"type": "disabled"}},
        }
        response = await asyncio.wait_for(
            asyncio.to_thread(self._converse, settings, request),
            timeout=self.timeout,
        )
        return parse_router_text(response)


def _log_decision(decision: RouteDecision) -> None:
    logger.info(
        "router router_source=%s route=%s confidence=%s needs_kb=%s search=%s filters=%s",
        "rule" if decision.source == "rules" else decision.source,
        decision.route,
        decision.confidence,
        decision.needs_kb,
        decision.search,
        decision.filters or {},
    )


def _hint_or_kb(message: str, fallback: RouteDecision) -> RouteDecision:
    """When Haiku is down or unsure, a message that names a CMS section still gets that
    section's live listing; everything else goes to the knowledge base as before."""
    hint = section_hint(message)
    if hint is None:
        return fallback
    route, filters = hint
    decision = RouteDecision(
        route, fallback.confidence, _quoted_search(message), filters, "hint",
        bool(KB_HINT_PATTERN.search(message)) and not COUNT_PATTERN.search(message),
    )
    _log_decision(decision)
    return decision


async def route_query(
    message: str,
    settings: Settings,
    classifier: RouterClassifier | None = None,
) -> RouteDecision:
    rule_decision = deterministic_route(message)
    if rule_decision is not None:
        _log_decision(rule_decision)
        return rule_decision
    if not settings.ROUTER_ENABLED:
        decision = RouteDecision("knowledge_base", 1.0, source="disabled")
        _log_decision(decision)
        return decision

    router = classifier or BedrockHaikuClassifier()
    decision: RouteDecision | None = None
    for attempt in range(1, ROUTER_ATTEMPTS + 1):
        try:
            raw = await router.classify(message, settings)
            if isinstance(raw, str):
                raw = json.loads(raw)
            decision = validate_router_payload(raw, settings.ROUTER_CONFIDENCE_THRESHOLD)
            break
        except Exception as exc:  # any router failure must fall back, but visibly
            detail = re.sub(r"\s+", " ", str(exc)).strip()[:200]
            logger.warning(
                "router router_source=fallback route=knowledge_base confidence=0.0 "
                "fallback_reason=%s: %s attempt=%s",
                type(exc).__name__,
                detail,
                attempt,
            )
    if decision is None:
        return _hint_or_kb(message, RouteDecision("knowledge_base", 0.0, source="fallback"))
    if decision.source == "fallback":
        logger.info(
            "router router_source=fallback route=knowledge_base confidence=%s "
            "fallback_reason=low_confidence",
            decision.confidence,
        )
        return _hint_or_kb(message, decision)
    _log_decision(decision)
    return decision


async def execute_query_route(
    message: str,
    settings: Settings,
    classifier: RouterClassifier | None = None,
    cms_client: Any | None = None,
) -> QueryExecution:
    """Route a query and invoke only the fixed tool selected by that route."""
    decision = await route_query(message, settings, classifier)
    if decision.route not in CMS_ROUTES:
        logger.info("router selected_tool=none route=%s", decision.route)
        return QueryExecution(decision)

    from app.tools.cms_catalog_tool import execute_cms_tool

    execution = await execute_cms_tool(decision, message, settings, cms_client)
    logger.info(
        "router selected_tool=%s outcome=%s records=%s needs_kb=%s",
        decision.route,
        execution.outcome,
        len(execution.records),
        decision.needs_kb,
    )
    return execution


ROUTE_LABELS = {
    "events": "event",
    "latest_books": "latest books",
    "rare_books": "rare books",
    "catalogue": "Catalogue of Holdings",
    "holdings_search": "PMML collections",
    "publications": "publications",
    "occasional_papers": "occasional papers",
    "fellowships": "fellowship",
    "archives": "archives",
    "projects": "research projects",
    "news": "news",
    "press_releases": "press releases",
    "media": "photo and video albums",
    "planetarium": "Nehru Planetarium",
    "conference_facilities": "conference facilities",
    "prime_ministers": "Prime Ministers",
    "seminars": "seminars",
}


def apply_execution(execution: QueryExecution, provider_req: Any) -> None:
    """Attach CMS data to the provider request and decide whether KB retrieval runs.

    - CMS hit: CMS data is the context; KB retrieval only when the router set needs_kb.
    - CMS miss or outage: a short factual note plus normal KB retrieval, so Sonnet can
      still answer from the knowledge base without inventing listings.
    - Non-CMS routes: unchanged KB behaviour.
    """
    route = execution.decision.route
    if route not in CMS_ROUTES:
        return
    if execution.outcome == "ok":
        provider_req.event_context = execution.context
        provider_req.kb_enabled = execution.decision.needs_kb
        return
    label = ROUTE_LABELS.get(route, "PMML")
    status = (
        "is temporarily unavailable"
        if execution.outcome == "unavailable"
        else "returned no matching records for this request"
    )
    provider_req.event_context = (
        f"LIVE PMML CMS LOOKUP: the live {label} listing {status}. "
        "Do not invent listings, titles, dates or links. Answer from the knowledge base "
        "context if it is relevant; otherwise say the item was not found in the current "
        "PMML listing and suggest checking https://pmml.gov.in."
    )
    provider_req.kb_enabled = True
