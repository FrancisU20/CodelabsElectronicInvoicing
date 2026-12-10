from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class IntentMessage:
    issuer_id: str
    intent_id: str
    resource_id: str
