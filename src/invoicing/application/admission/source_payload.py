from dataclasses import dataclass
from datetime import datetime
from typing import Never

from invoicing.application.admission.admission_error import (
    SOURCE_PAYLOAD_EXPIRED,
    SOURCE_UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import DOCUMENT_PREFIX, batch_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.retention_window import FINAL_AT, FINAL_RETENTION
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.objects.object_unavailable import ObjectUnavailable
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_store import StateStore

SOURCE_PAYLOAD_UNAVAILABLE = "SourcePayloadUnavailable"


@dataclass(frozen=True, slots=True)
class SourcePayload:
    store: StateStore
    journal: AdmissionJournal
    observer: TransitionObserver

    def read(
        self, target: AdmissionTarget, header: StateItem, now: datetime
    ) -> dict[str, JsonValue]:
        try:
            end = self._terminal_time(target, header)
            if end is not None and now >= end + FINAL_RETENTION:
                raise AdmissionError(SOURCE_PAYLOAD_EXPIRED)
            owner = header.attributes.get("admissionKey")
            if not isinstance(owner, str):
                raise ValueError("Missing admission key")
            identifier = header.key.partition_key.removeprefix(DOCUMENT_PREFIX)
            return self.journal.payload(target, owner, identifier, header=header)
        except AdmissionError as error:
            if error.code == SOURCE_PAYLOAD_EXPIRED:
                raise
            self._unavailable()
        except (ObjectUnavailable, ValueError, OverflowError):
            self._unavailable()

    def _terminal_time(self, target: AdmissionTarget, header: StateItem) -> datetime | None:
        if "batchId" in header.attributes:
            batch = header.attributes["batchId"]
            if not isinstance(batch, str):
                raise ValueError("Invalid batch reference")
            parent = self.store.get_strong(batch_header_key(batch))
            if (
                parent is None
                or parent.attributes.get("issuerId") != target.issuer_id
                or parent.attributes.get("fiscalEnvironment") != target.environment
            ):
                raise ValueError("Missing source batch")
            stamp = parent.attributes.get("closedAt")
        else:
            stamp = header.attributes.get(FINAL_AT)
        if stamp is None:
            return None
        if not isinstance(stamp, str):
            raise ValueError("Invalid terminal timestamp")
        instant = datetime.fromisoformat(stamp)
        if instant.tzinfo is None:
            raise ValueError("Missing terminal time zone")
        return instant

    def _unavailable(self) -> Never:
        self.observer.increment(SOURCE_PAYLOAD_UNAVAILABLE)
        raise AdmissionError(SOURCE_UNAVAILABLE) from None
