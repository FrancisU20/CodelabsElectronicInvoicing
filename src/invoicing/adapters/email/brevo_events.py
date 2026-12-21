from datetime import UTC, datetime

import httpx

from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.ports.services.brevo_event_report import ReportEntry

REPORT_URL = "https://api.brevo.com/v3/smtp/statistics/events"
PAGE_SIZE = 100
MAX_PAGES = 3
REPORT_DAYS = 90
STATUS = {
    "delivered": DeliveryStatus.DELIVERED,
    "hardBounces": DeliveryStatus.BOUNCED,
    "hardBounce": DeliveryStatus.BOUNCED,
    "spam": DeliveryStatus.COMPLAINED,
    "deferred": DeliveryStatus.DEFERRED,
    "softBounces": DeliveryStatus.DEFERRED,
    "softBounce": DeliveryStatus.DEFERRED,
}
INFORMATIONAL = {
    "requests",
    "opened",
    "clicks",
    "uniqueOpened",
    "proxyOpen",
    "uniqueProxyOpen",
    "loadedByProxy",
}


class BrevoEvents:
    def __init__(self, key: str, transport: httpx.BaseTransport | None = None) -> None:
        if not key:
            raise ValueError("Missing Brevo credential")
        self._key = key
        self._transport = transport

    def read(self, message_id: str) -> tuple[ReportEntry, ...]:
        if not message_id.isprintable() or not message_id.strip() or "@" not in message_id:
            raise ValueError("Invalid Brevo message identifier")
        try:
            with httpx.Client(
                headers={"api-key": self._key},
                timeout=3,
                trust_env=False,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                return self._page(client, message_id, 0)
        except (httpx.HTTPError, ValueError, OverflowError, RecursionError):
            raise ValueError("Brevo report unavailable or outside scope") from None

    def _page(self, client: httpx.Client, identifier: str, offset: int) -> tuple[ReportEntry, ...]:
        if offset >= MAX_PAGES * PAGE_SIZE:
            raise ValueError("Brevo pagination limit reached")
        reply = client.get(
            REPORT_URL,
            params={
                "messageId": identifier,
                "days": REPORT_DAYS,
                "limit": PAGE_SIZE,
                "offset": offset,
            },
        )
        reply.raise_for_status()
        payload: object = reply.json()
        match payload:
            case {"events": list(events)} if len(events) <= PAGE_SIZE:
                entries = tuple(
                    entry for event in events if (entry := _entry(event, identifier)) is not None
                )
                if len(events) < PAGE_SIZE:
                    return entries
                return entries + self._page(client, identifier, offset + PAGE_SIZE)
        raise ValueError("Invalid Brevo report")


def _entry(event: object, identifier: str) -> ReportEntry | None:
    match event:
        case {
            "messageId": str(identity),
            "email": str(address),
            "event": str(kind),
            "date": str(stamp),
        } if identity == identifier and address:
            instant = datetime.fromisoformat(stamp)
            if instant.utcoffset() is None:
                raise ValueError("Missing event timezone")
            if kind in INFORMATIONAL:
                return None
            if kind in STATUS:
                return address, STATUS[kind], instant.astimezone(UTC)
    raise ValueError("Unrecognized Brevo event")
