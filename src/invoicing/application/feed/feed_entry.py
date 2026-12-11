from dataclasses import dataclass

from invoicing.application.feed.feed_error import UNAVAILABLE, FeedError
from invoicing.application.feed.feed_event_type import FeedEventType
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_item import StateItem


@dataclass(frozen=True, slots=True)
class FeedEntry:
    sequence: int
    event_id: str
    document_id: str
    revision: int
    fiscal_status: FiscalStatus
    missing_sequential: int | None = None
    event_type: FeedEventType | None = None

    @classmethod
    def read(cls, item: StateItem) -> "FeedEntry":
        match item.attributes:
            case {
                "seq": int(sequence),
                "eventId": str(event_id),
                "documentId": str(document_id),
                "revision": int(revision),
                "fiscalStatus": str(status),
            } if (
                type(sequence) is int
                and type(revision) is int
                and status in FiscalStatus
                and status != FiscalStatus.ADMISSION_PENDING
            ):
                missing = item.attributes.get("missingSequential")
                kind = item.attributes.get("eventType")
                return cls(
                    sequence,
                    event_id,
                    document_id,
                    revision,
                    FiscalStatus(status),
                    missing if type(missing) is int else None,
                    FeedEventType(kind)
                    if isinstance(kind, str) and kind in FeedEventType
                    else None,
                )
            case _:
                raise FeedError(UNAVAILABLE)

    def fields(self) -> dict[str, JsonValue]:
        return {
            "seq": str(self.sequence),
            "eventId": self.event_id,
            "documentId": self.document_id,
            "revision": self.revision,
            "fiscalStatus": self.fiscal_status,
            **({"eventType": self.event_type} if self.event_type is not None else {}),
            **(
                {"missingSequential": self.missing_sequential}
                if self.missing_sequential is not None
                else {}
            ),
        }
