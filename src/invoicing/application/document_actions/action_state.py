from dataclasses import dataclass
from typing import Self

from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.document_actions.action_kind import ActionKind
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem


@dataclass(frozen=True, slots=True)
class ActionState:
    target: AdmissionTarget
    document_id: str
    reference: str
    kind: ActionKind
    revision: int
    owner: str
    digest: str
    status: ReservationState
    nominal_deadline: str | None
    requested_at: str
    outcome: str | None
    evidence: str | None

    @classmethod
    def read(cls, row: StateItem) -> Self:
        fields = row.attributes
        match fields:
            case {
                "issuerId": str(issuer),
                "fiscalEnvironment": str(environment),
                "resourceId": str(document),
                "reference": str(reference),
                "operation": str(operation),
                "revision": int(revision),
                "ownerAdmissionKey": str(owner),
                "payloadHash": str(digest),
                "state": str(state),
                "requestedAt": str(requested_at),
            } if type(revision) is int:
                deadline = fields.get("nominalDeadline")
                outcome = fields.get("outcome")
                evidence = fields.get("evidenceRef")
                return cls(
                    AdmissionTarget(issuer, FiscalEnvironment(environment)),
                    document,
                    reference,
                    ActionKind(operation),
                    revision,
                    owner,
                    digest,
                    ReservationState(state),
                    deadline if isinstance(deadline, str) else None,
                    requested_at,
                    outcome if isinstance(outcome, str) else None,
                    evidence if isinstance(evidence, str) else None,
                )
            case _:
                raise AdmissionError(UNAVAILABLE)
