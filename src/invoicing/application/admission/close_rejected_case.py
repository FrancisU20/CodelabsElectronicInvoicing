import re
from datetime import datetime

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.correction_identity import CORRECTION_OWNER
from invoicing.application.admission.credit_release import release_credit
from invoicing.application.admission.prepare_correction import CORRECTABLE_STATES
from invoicing.application.admission.retention_window import terminal_fields
from invoicing.application.batch_counters import CLOSED, move_row
from invoicing.application.document_effects import ABSENT
from invoicing.domain.dispatch.correction_class import CorrectionClass
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore

OPERATOR_REFERENCE = "operatorRef"
CLOSED_WITHOUT_CORRECTION = "closedWithoutCorrection"
EVIDENCE_REFERENCE = re.compile(r"[A-Za-z0-9._-]{1,128}")


class CloseRejectedCase:
    def __init__(self, store: StateStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    def execute(
        self,
        target: AdmissionTarget,
        document_id: str,
        cause: CorrectionClass,
        evidence: str,
        *,
        operator: str,
    ) -> bool:
        if (
            EVIDENCE_REFERENCE.fullmatch(evidence) is None
            or EVIDENCE_REFERENCE.fullmatch(operator) is None
            or cause is CorrectionClass.WARNING
        ):
            raise ValueError("Invalid administrative evidence")
        key = document_header_key(document_id)
        header = self._store.get_strong(key)
        if header is None or not _eligible(header, target):
            return False
        revision = header.attributes.get("revision")
        status = header.attributes.get("fiscalStatus")
        if type(revision) is not int or not isinstance(status, str):
            return False
        now = self._clock.now()
        audit = StatePut(
            StateItem(
                StateKey(key.partition_key, f"CLOSE#rev-{revision}"),
                {
                    "cause": cause,
                    "evidenceRef": evidence,
                    OPERATOR_REFERENCE: operator,
                    "closedAt": now.isoformat(),
                },
            ),
            (ABSENT,),
        )
        close = _close_case(header, target, revision, now)
        try:
            self._store.transact(
                (
                    close,
                    audit,
                    *release_credit(header, target),
                    *move_row(self._store, header, CLOSED),
                )
            )
        except PreconditionFailed:
            return False
        return True


def _eligible(header: StateItem, target: AdmissionTarget) -> bool:
    fields = header.attributes
    return (
        fields.get("issuerId") == target.issuer_id
        and fields.get("fiscalEnvironment") == target.environment
        and fields.get("fiscalStatus") in CORRECTABLE_STATES
        and CORRECTION_OWNER not in fields
        and CLOSED_WITHOUT_CORRECTION not in fields
    )


def _close_case(
    header: StateItem, target: AdmissionTarget, revision: int, now: datetime
) -> StatePatch:
    key = header.key
    status = str(header.attributes["fiscalStatus"])
    return StatePatch(
        key,
        StateChanges(assign={CLOSED_WITHOUT_CORRECTION: True, **terminal_fields(CLOSED, now)}),
        (
            StateCondition(
                equal={
                    "issuerId": target.issuer_id,
                    "fiscalEnvironment": target.environment,
                    "revision": revision,
                    "fiscalStatus": status,
                },
                absent=frozenset({CORRECTION_OWNER, CLOSED_WITHOUT_CORRECTION}),
            ),
        ),
    )
