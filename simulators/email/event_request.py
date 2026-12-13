from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from simulators.inputs import identifier, text


@dataclass(frozen=True, slots=True)
class EventRequest:
    provider: str
    kind: str
    message_id: str
    timestamp: datetime
    environment: str

    @classmethod
    def parse(cls, request: Mapping[str, object]) -> "EventRequest":
        provider = text(request, "provider")
        kind = text(request, "kind")
        timestamp = datetime.fromisoformat(text(request, "timestamp"))
        environment = text(request, "environment") if "environment" in request else "dev"
        if provider not in {"ses", "brevo"} or kind not in {"delivery", "complaint"}:
            raise ValueError("Unknown synthetic email event")
        if timestamp.tzinfo is None or environment not in {"dev", "certification", "production"}:
            raise ValueError("Expected a timestamp with offset and a known environment")
        return cls(provider, kind, identifier(request, "messageId"), timestamp, environment)
