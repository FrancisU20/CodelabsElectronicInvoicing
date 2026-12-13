from datetime import timedelta

from invoicing.application.admission.prepare_correction import CORRECTABLE_STATES
from invoicing.application.dispatch.fiscal_rejection import FIRST_REJECTED_AT
from invoicing.application.document_effects import ABSENT
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import DUE_ATTRIBUTES, DUE_PARTITION, DUE_TIME, due_shard
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore

CORRECTION_DEADLINE = "CORRECTION_DUE#"
WARNING = "WARNING"
EXPIRED = "EXPIRED"
RECTIFICATION_WINDOW = timedelta(hours=24)
WARNING_LEAD = timedelta(hours=2)


def correction_deadlines(
    document: DocumentProgress, header: StateItem | None, rejection: dict[str, str | int]
) -> tuple[StatePut, ...]:
    detected = rejection.get(FIRST_REJECTED_AT)
    if type(detected) is not int or header is None or FIRST_REJECTED_AT in header.attributes:
        return ()
    return tuple(
        StatePut(
            StateItem(
                StateKey(header.key.partition_key, f"{CORRECTION_DEADLINE}{stage}"),
                {
                    "documentId": document.identifier,
                    "issuerId": document.target.issuer_id,
                    "fiscalEnvironment": document.target.environment,
                    FIRST_REJECTED_AT: detected,
                    DUE_PARTITION: due_shard(
                        document.target.environment, f"{document.identifier}-{stage}"
                    ),
                    DUE_TIME: detected + int(window.total_seconds() * 1000),
                },
            ),
            (ABSENT,),
        )
        for stage, window in (
            (WARNING, RECTIFICATION_WINDOW - WARNING_LEAD),
            (EXPIRED, RECTIFICATION_WINDOW),
        )
    )


class RejectionMonitor:
    def __init__(self, store: StateStore, observer: TransitionObserver) -> None:
        self._store = store
        self._observer = observer

    def reconcile(self, key: StateKey, environment: FiscalEnvironment) -> bool:
        timer = self._store.get_strong(key)
        if timer is None or timer.attributes.get("fiscalEnvironment") != environment:
            return False
        detected = timer.attributes.get(FIRST_REJECTED_AT)
        due = timer.attributes.get(DUE_TIME)
        if type(detected) is not int or type(due) is not int:
            return False
        document = self._store.get_strong(StateKey(key.partition_key, "HEADER"))
        try:
            self._store.transact(
                (
                    StatePatch(
                        key,
                        StateChanges(remove=DUE_ATTRIBUTES),
                        (StateCondition(equal={DUE_TIME: due}),),
                    ),
                )
            )
        except PreconditionFailed:
            return False
        if document is not None and _unresolved(document, detected):
            stage = key.sort_key.removeprefix(CORRECTION_DEADLINE)
            self._observer.increment(
                "CorrectionDeadlineWarning" if stage == WARNING else "CorrectionDeadlineExpired"
            )
        return True


def _unresolved(document: StateItem, detected: int) -> bool:
    fields = document.attributes
    return (
        fields.get(FIRST_REJECTED_AT) == detected
        and fields.get("closedWithoutCorrection") is not True
        and (
            fields.get("fiscalStatus") in CORRECTABLE_STATES
            or "correctionOwnerAdmissionKey" in fields
        )
    )
