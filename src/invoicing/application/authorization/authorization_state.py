from dataclasses import dataclass

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.authorization.authorization_settings import BASE, HELD, NEXT_POLL
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.fiscal_generation import STALE_GENERATION_WORK, generation_can_process
from invoicing.application.series.series_document import SeriesDocument
from invoicing.application.signing.signed_revision import SignedRevision
from invoicing.application.stale_fiscal_generation import StaleFiscalGeneration
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.state.state_value import StateScalar

POLLABLE = frozenset(
    {FiscalStatus.SRI_RECEIVED, FiscalStatus.AUTH_PENDING, FiscalStatus.RECONCILING}
)


@dataclass(frozen=True, slots=True)
class AuthorizationState:
    header: StateItem
    document: SeriesDocument
    signed: SignedRevision
    access_key: str
    holds_turn: bool
    attempt_id: str | None
    turn_version: int | None
    base: int
    next_poll: int

    @classmethod
    def load(
        cls, store: StateStore, progress: DocumentProgress, observer: TransitionObserver
    ) -> "AuthorizationState | None":
        header = store.get_strong(document_header_key(progress.identifier))
        document = SeriesDocument.read(header, progress) if header is not None else None
        if header is None or document is None or document.status not in POLLABLE:
            return None
        if not generation_can_process(store, progress.target, header):
            observer.increment(STALE_GENERATION_WORK)
            raise StaleFiscalGeneration
        match header.attributes:
            case {
                "accessKey": str(access_key),
                "currentAttemptId": str(attempt_id),
                "authorizationHoldsTurn": bool(held),
                "authorizationBaseAt": int(base),
                "nextAuthorizationAt": int(due),
            } if type(base) is int and type(due) is int:
                signed = store.get_strong(
                    StateKey(header.key.partition_key, f"REV#{progress.revision}")
                )
                if signed is None:
                    raise ValueError("Missing signed revision")
                turn_version = _turn_version(store, header.key, attempt_id) if held else None
                return cls(
                    header,
                    document,
                    SignedRevision.read(signed),
                    access_key,
                    held,
                    attempt_id,
                    turn_version,
                    base,
                    due,
                )
            case _:
                raise ValueError(f"Missing authorization context ({BASE}, {HELD}, {NEXT_POLL})")

    def condition(self, *, absent: frozenset[str] = frozenset()) -> StateCondition:
        fields: dict[str, StateScalar] = {
            "fiscalStatus": self.document.status,
            "revision": self.document.progress.revision,
            "accessKey": self.access_key,
            **({"currentAttemptId": self.attempt_id} if self.holds_turn else {}),
        }
        return StateCondition(equal=fields, absent=absent)

    @property
    def evidence_key(self) -> str:
        progress = self.document.progress
        target = progress.target
        prefix = f"authorized/{target.environment}/{target.issuer_id}/{self.access_key}"
        return f"{prefix}/rev-{progress.revision}.xml.gz"

    @property
    def attempt_path(self) -> str:
        target = self.document.progress.target
        return (
            f"attempts/{target.environment}/{target.issuer_id}/{self.access_key}/{self.attempt_id}"
        )


def _turn_version(store: StateStore, header: StateKey, attempt_id: str) -> int:
    attempt = store.get_strong(StateKey(header.partition_key, f"ATTEMPT#{attempt_id}"))
    version = attempt.attributes.get("turnVersion") if attempt is not None else None
    if type(version) is not int:
        raise ValueError("Missing turn version for reconciled attempt")
    return version
