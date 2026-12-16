import re

from app.config import Settings
from app.schemas.chat import Action


PLANETARIUM_PATTERN = re.compile(
    r"\b(?:nehru\s+)?planetarium\b|\bplanetarium\s+(?:ticket|tickets|booking|book|price|show)s?\b",
    re.IGNORECASE,
)
TICKET_PATTERN = re.compile(
    r"\b(?:"
    r"book|booking|buy|reserve|ticket|tickets|"
    r"price|prices|"
    r"entry|museum\s+entry|entry\s+ticket|entry\s+pass|"
    r"visit|visiting|visitor|"
    r"plan\s+a?\s*visit|"
    r"family\s+visit|"
    r"group\s+visit|"
    r"school\s+visit|"
    r"trip|tour|"
    r"how\s+to\s+visit|"
    r"how\s+to\s+book"
    r")\b"
    r"|\blight\s+and\s+sound\s+show\b",
    re.IGNORECASE,
)


def booking_action_for(message: str, settings: Settings) -> Action | None:
    """Return only trusted, configured booking actions for ticket-related text."""
    if PLANETARIUM_PATTERN.search(message):
        if settings.PMML_PLANETARIUM_BOOKING_URL:
            return Action(
                type="booking",
                label="Book Nehru Planetarium Tickets",
                url=settings.PMML_PLANETARIUM_BOOKING_URL,
                external=True,
            )
        return None

    if TICKET_PATTERN.search(message):
        return Action(
            type="booking",
            label="Book PMML Tickets",
            url=settings.PMML_BOOKING_URL,
            external=True,
        )
    return None