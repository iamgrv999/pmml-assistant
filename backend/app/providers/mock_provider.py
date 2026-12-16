import asyncio
from app.config import Settings
from app.providers.base import AIProvider, ProviderRequest, ProviderResponse, Source

class MockProvider(AIProvider):
    def __init__(self, settings: Settings):
        self.settings = settings
        self.knowledge = {}
        self._load_knowledge()

    def _load_knowledge(self):
        topics = {
            "museum": ["museum", "sangrahalaya", "gallery", "galleries", "ticket", "tickets", "admission", "entry", "book", "booking", "exhibition"],
            "visitor": ["timing", "timings", "hours", "open", "visit", "visiting", "location", "directions", "how to reach", "address", "parking", "accessibility"],
            "library": ["library", "book", "books", "catalogue", "opac", "rare", "reading", "membership"],
            "archives": ["archive", "archives", "digital", "research", "records", "manuscript", "documents"],
            "planetarium": ["planetarium", "nehru planetarium", "show", "astronomy", "sky", "stars", "space"],
            "contact": ["contact", "phone", "email", "address", "telephone", "reach"],
            "about": ["about", "pmml", "prime minister", "prime ministers", "history", "teen murti"]
        }
        
        for topic, keywords in topics.items():
            self.knowledge[topic] = {"keywords": keywords, "content": f"Sample information about {topic} at PMML.", "sources": [Source(title=f"{topic.title()} Info", url="https://pmml.gov.in")]}

    async def answer(self, request: ProviderRequest) -> ProviderResponse:
        await asyncio.sleep(0.3)
        msg = request.message.lower()
        matched_topic = None
        
        for topic, data in self.knowledge.items():
            if any(kw in msg for kw in data["keywords"]):
                matched_topic = topic
                break
                
        follow_up_phrases = (
            "what about",
            "how about",
            "and what",
            "and how",
            "and where",
            "and when",
            "and its",
            "and their",
            "tell me more",
            "more details",
            "more information",
            "where is it",
            "when is it",
            "how much",
            "what are its",
            "what are their",
        )

        is_follow_up = any(
            phrase in msg
            for phrase in follow_up_phrases
        )

        if not matched_topic and is_follow_up:
            for past_msg in reversed(request.history):
                if past_msg.get("role") != "user":
                    continue

                past_text = past_msg.get("content", "").lower()

                if past_text == msg:
                    continue

                for topic, data in self.knowledge.items():
                    if any(
                        keyword in past_text
                        for keyword in data["keywords"]
                    ):
                        matched_topic = topic
                        break

                if matched_topic:
                    break

        meta = {"provider": "mock", "mode": "demo", "note": "Sample content - not production data"}

        if matched_topic:
            ans = f"This is mock info about {matched_topic}. For real details, please visit the official PMML website."
            return ProviderResponse(
                answer=ans,
                status="answered",
                sources=self.knowledge[matched_topic]["sources"],
                provider_metadata=meta
            )
        else:
            return ProviderResponse(
                answer="I couldn't find information regarding your query.",
                status="not_found",
                escalation_recommended=True,
                escalation_reason="No relevant approved content was found.",
                provider_metadata=meta
            )

    async def readiness(self) -> bool:
        return True
