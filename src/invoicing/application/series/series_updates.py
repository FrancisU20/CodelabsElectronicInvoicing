from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.series.series_document import SeriesDocument
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_value import StateValue

DELEGATED_TURN = "delegatedTurn"
HOLD_FIELDS = frozenset({"orderHoldUntil", "waitingForSequence", DELEGATED_TURN})


def update_document(document: SeriesDocument, changes: StateChanges) -> StatePatch:
    return StatePatch(
        document_header_key(document.progress.identifier), changes, (document.condition(),)
    )


def hold_document(
    document: SeriesDocument,
    until: int,
    observer: TransitionObserver,
    *,
    cause: TransitionCause = TransitionCause.STANDARD,
) -> StatePatch:
    changes: dict[str, StateValue] = {"orderHoldUntil": until}
    if document.status != FiscalStatus.ORDER_HOLD:
        changes["fiscalStatus"] = FiscalStatus.apply(
            Transition(document.status, FiscalStatus.ORDER_HOLD, cause), observer
        )
    return update_document(
        document,
        StateChanges(assign=changes, remove=frozenset({"waitingForSequence", "errorCode"})),
    )
