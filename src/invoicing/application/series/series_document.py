from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.series.series_identity import MAX_SEQUENTIAL, SeriesIdentity
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.state.state_value import StateScalar


@dataclass(frozen=True, slots=True)
class SeriesDocument:
    progress: DocumentProgress
    series: SeriesIdentity
    sequential: int
    issue_date: date
    status: FiscalStatus
    hold_until: int | None
    waiting_for: int | None
    client_id: str | None = None

    @classmethod
    def load(cls, store: StateStore, document: DocumentProgress) -> SeriesDocument | None:
        stored = store.get_strong(document_header_key(document.identifier))
        if stored is None:
            return None
        return cls.read(stored, document)

    @classmethod
    def read(cls, stored: StateItem, document: DocumentProgress) -> SeriesDocument | None:
        match stored.attributes:
            case {
                "seriesKey": str(partition),
                "sequential": int(sequential),
                "issueDate": str(issue_date),
                "issuerId": issuer,
                "fiscalEnvironment": environment,
                "revision": revision,
                "fiscalStatus": str(status),
            } if (
                issuer == document.target.issuer_id
                and environment == document.target.environment
                and revision == document.revision
                and type(sequential) is int
                and 0 < sequential <= MAX_SEQUENTIAL
                and status in FiscalStatus
            ):
                series = SeriesIdentity.read(partition)
                if series.environment != environment:
                    return None
                hold = stored.attributes.get("orderHoldUntil")
                waiting = stored.attributes.get("waitingForSequence")
                client = stored.attributes.get("clientId")
                return cls(
                    document,
                    series,
                    sequential,
                    date.fromisoformat(issue_date),
                    FiscalStatus(status),
                    hold if type(hold) is int else None,
                    waiting if type(waiting) is int else None,
                    client if isinstance(client, str) and client else None,
                )
            case _:
                return None

    def condition(self) -> StateCondition:
        fields: dict[str, StateScalar] = {
            "fiscalStatus": self.status,
            "revision": self.progress.revision,
        }
        if self.hold_until is None:
            return StateCondition(equal=fields, absent=frozenset({"orderHoldUntil"}))
        return StateCondition(equal={**fields, "orderHoldUntil": self.hold_until})
