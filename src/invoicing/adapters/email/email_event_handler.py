from datetime import UTC, datetime
from hashlib import sha256
from hmac import compare_digest
from json import loads

from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.email_event import EmailEvent
from invoicing.application.delivery.email_ingress import EmailIngress
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.ulid import ULID_ENTROPY_BITS, encode_ulid
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

SES_TYPES = {
    "Delivery": DeliveryStatus.DELIVERED,
    "Complaint": DeliveryStatus.COMPLAINED,
    "Bounce": DeliveryStatus.BOUNCED,
    "DeliveryDelay": DeliveryStatus.DEFERRED,
}
BREVO_TYPES = {
    "delivered": DeliveryStatus.DELIVERED,
    "spam": DeliveryStatus.COMPLAINED,
    "hard_bounce": DeliveryStatus.BOUNCED,
    "deferred": DeliveryStatus.DEFERRED,
}


class EmailEventHandler:
    def __init__(
        self,
        ingress: EmailIngress,
        attempts: DeliveryAttemptIndex,
        environment: FiscalEnvironment,
        *,
        ses_topic: str,
        brevo_secret: bytes | None,
        dev: bool,
    ) -> None:
        if (
            not ses_topic
            or brevo_secret == b""
            or (brevo_secret is None and (dev or environment != FiscalEnvironment.CERTIFICATION))
        ):
            raise ValueError("Email event sources require a fixed topic and webhook credential")
        self._ingress = ingress
        self._attempts = attempts
        self._environment = environment
        self._tags = frozenset({environment, "dev"} if dev else {environment})
        self._ses_topic = ses_topic
        self._brevo_secret = brevo_secret

    def ses(self, event: object) -> None:
        match event:
            case {
                "Records": [
                    {
                        "EventSource": "aws:sns",
                        "Sns": {
                            "TopicArn": topic,
                            "MessageId": str(identifier),
                            "Message": str(message),
                        },
                    }
                ]
            } if topic == self._ses_topic:
                payload: object = loads(message)
                self._ses_notification(payload, identifier)
            case _:
                raise ValueError("Unrecognized SES notification source")

    def _ses_notification(self, payload: object, identifier: str) -> None:
        if not isinstance(payload, dict):
            raise ValueError("Invalid SES notification")
        match payload:
            case {
                "eventType": str(kind),
                "mail": {
                    "destination": [str(recipient)],
                    "tags": {
                        "deliveryAttemptId": [str(attempt)],
                        "environment": [environment],
                    },
                },
            } as record if environment in self._tags and kind in SES_TYPES:
                detail: object = record.get(kind[:1].lower() + kind[1:])
                if not isinstance(detail, dict) or not isinstance(
                    stamp := detail.get("timestamp"), str
                ):
                    raise ValueError("Missing SES event timestamp")
                if kind == "Bounce" and detail.get("bounceType") != "Permanent":
                    return
                occurred = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                self._receive(
                    EmailProvider.SES, identifier, attempt, recipient, SES_TYPES[kind], occurred
                )
            case _:
                raise ValueError("SES event has invalid environment or delivery binding")

    def brevo(self, event: object, credential: bytes) -> None:
        if self._brevo_secret is None or not compare_digest(credential, self._brevo_secret):
            raise ValueError("Invalid email webhook credential")
        match event:
            case {
                "event": str(kind),
                "email": str(recipient),
                "id": int(identifier),
                "ts_event": int(stamp),
                "X-Mailin-custom": str(tags),
            } if kind in BREVO_TYPES and type(stamp) is int and type(identifier) is int:
                attempt, environment = _brevo_tags(tags)
                if environment not in self._tags:
                    raise ValueError("Brevo event environment mismatch")
                self._receive(
                    EmailProvider.BREVO,
                    str(identifier),
                    attempt,
                    recipient,
                    BREVO_TYPES[kind],
                    datetime.fromtimestamp(stamp, UTC),
                )
            case _:
                raise ValueError("Invalid Brevo webhook")

    def _receive(
        self,
        provider: EmailProvider,
        identifier: str,
        attempt: str,
        recipient: str,
        status: DeliveryStatus,
        occurred: datetime,
    ) -> None:
        digest = sha256(f"{provider}/{attempt}/{identifier}/{status}".encode()).digest()
        entropy = int.from_bytes(digest[: ULID_ENTROPY_BITS // 8])
        event = EmailEvent(
            self._environment,
            "",
            encode_ulid(occurred, entropy),
            attempt,
            recipient,
            status,
            occurred,
        )
        self._ingress.receive_bound(event, provider, self._attempts)


def _brevo_tags(value: str) -> tuple[str, str]:
    segments = tuple(segment.partition(":") for segment in value.split("|"))
    match segments:
        case (("deliveryAttemptId", ":", attempt), ("environment", ":", environment)):
            return attempt, environment
        case _:
            raise ValueError("Brevo event has no delivery binding")
