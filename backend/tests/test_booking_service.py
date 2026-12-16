import pytest
from pydantic import ValidationError

from app.config import Settings
from app.schemas.chat import Action
from app.services.booking_service import booking_action_for


def settings(**overrides):
    values = {
        "AI_PROVIDER": "mock",
        "_env_file": None,
        "PMML_PLANETARIUM_BOOKING_URL": "https://tickets.example/planetarium",
    }
    values.update(overrides)
    return Settings(**values)


@pytest.mark.parametrize(
    "question",
    ["How do I book tickets?", "What is the ticket price?", "Can I reserve museum entry?", "Tell me about the Light and Sound Show"],
)
def test_museum_ticket_intent_returns_pmml_action(question):
    action = booking_action_for(question, settings())

    assert action is not None
    assert action.label == "Book PMML Tickets"
    assert action.url == "https://pmml.gov.in/book-now"
    assert action.external is True


def test_planetarium_intent_returns_planetarium_action():
    action = booking_action_for("How can I book Nehru Planetarium tickets?", settings())

    assert action is not None
    assert action.label == "Book Nehru Planetarium Tickets"
    assert action.url == "https://tickets.example/planetarium"


def test_planetarium_takes_priority_over_generic_ticket_intent():
    action = booking_action_for("Book museum and planetarium tickets", settings())

    assert action.label == "Book Nehru Planetarium Tickets"


def test_unrelated_question_has_no_action():
    assert booking_action_for("What is PMML?", settings()) is None


@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/plain,bad", "file:///tmp/a", "C:\\private\\a"])
def test_action_rejects_unsafe_urls(url):
    with pytest.raises(ValidationError):
        Action(type="booking", label="Book", url=url, external=True)