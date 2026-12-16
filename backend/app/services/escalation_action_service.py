import re

from app.schemas.chat import Action

ESCALATION_PATTERN = re.compile(
    r"(wrong answer|not helpful|not correct|support|complaint|need help|"
    r"escalate|talk to support|human agent|"
    r"गलत उत्तर|गलत जवाब|सही नहीं|मदद चाहिए|शिकायत|संपर्क करना|एस्केलेट|"
    r"galat jawab|galat uttar|sahi nahi|madad chahiye|support chahiye|"
    r"baat nahi bani|help chahiye|insaan se baat karni hai)",
    re.IGNORECASE
)


SEMANTIC_ESCALATION_PATTERN = re.compile(
    r"(doesn't answer|does not answer|not what i asked|"
    r"not what i was asking|"
    r"not accurate|incorrect information|wrong information|"
    r"official confirmation|"
    r"can someone verify|"
    r"verify this|"
    r"speak to someone|"
    r"talk to a person|"
    r"talk to someone|"
    r"human assistance|"
    r"human support|"
    r"this doesn't help|"
    r"this is not helpful|"
    r"i am not satisfied|"
    r"मुझे यह जानकारी सही नहीं लगती|"
    r"यह मेरे प्रश्न का उत्तर नहीं है|"
    r"मुझे किसी व्यक्ति से बात करनी है|"
    r"मुझे आधिकारिक पुष्टि चाहिए|"
    r"मुझे सहायता टीम से बात करनी है)",
    re.IGNORECASE
)

def escalation_action_for(message: str, allow_semantic: bool = False,):
    # print("ESCALATION INPUT:", message)

    regex_match = ESCALATION_PATTERN.search(message)
    semantic_match = (allow_semantic and SEMANTIC_ESCALATION_PATTERN.search(message))
    
    if regex_match or semantic_match:
        return Action(
            type="escalation",
            label="Contact PMML Support",
            url=None,
            external=False,
        )

    return None