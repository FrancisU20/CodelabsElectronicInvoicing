from invoicing.application.admission.admission_error import (
    BULK_CAPACITY_EXCEEDED,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.state.state_value import StateValue

PENDING_ROWS = "pendingRows"
OPEN_BATCHES = "openBatches"
ROW_LIMIT = "rowLimit"
BATCH_LIMIT = "batchLimit"
CAPACITY = "CAPACITY"
CAPACITY_REVISION = "capacityRevision"


def capacity_key(target: AdmissionTarget) -> StateKey:
    return StateKey(f"BATCH#CAPACITY#{target.environment}#{target.issuer_id}", CAPACITY)


def reservation(store: StateStore, target: AdmissionTarget, rows: int) -> StatePatch:
    if store.bulk_groups.slots and store.bulk_groups.group(target.issuer_id) is None:
        raise AdmissionError(UNAVAILABLE)
    key = capacity_key(target)
    ledger = store.get_strong(key)
    if ledger is None:
        raise AdmissionError(UNAVAILABLE)
    fields = ledger.attributes
    guard = _capacity_guard(fields, rows)
    return StatePatch(
        key,
        StateChanges(increment={PENDING_ROWS: rows, OPEN_BATCHES: 1, CAPACITY_REVISION: 1}),
        (guard,),
    )


def _capacity_guard(fields: dict[str, StateValue], rows: int) -> StateCondition:
    pending, opened = fields.get(PENDING_ROWS), fields.get(OPEN_BATCHES)
    maximum, batches = fields.get(ROW_LIMIT), fields.get(BATCH_LIMIT)
    if (
        type(pending) is not int
        or type(opened) is not int
        or type(maximum) is not int
        or type(batches) is not int
    ):
        raise AdmissionError(UNAVAILABLE)
    if maximum == batches == 0:
        raise AdmissionError(BULK_CAPACITY_EXCEEDED)
    if min(pending, opened, maximum, batches) < 0:
        raise AdmissionError(UNAVAILABLE)
    if pending + rows > maximum or opened >= batches:
        raise AdmissionError(BULK_CAPACITY_EXCEEDED)
    return StateCondition(
        equal={ROW_LIMIT: maximum, BATCH_LIMIT: batches},
        less_than={PENDING_ROWS: maximum - rows + 1, OPEN_BATCHES: batches},
    )


def adjust(target: AdmissionTarget, *, rows: int = 0, batches: int = 0) -> StatePatch:
    return balance_patch(capacity_key(target), rows=rows, batches=batches)


def balance_patch(key: StateKey, *, rows: int, batches: int = 0) -> StatePatch:
    increments = {
        name: delta for name, delta in ((PENDING_ROWS, rows), (OPEN_BATCHES, batches)) if delta
    }
    return StatePatch(
        key,
        StateChanges(increment={**increments, CAPACITY_REVISION: 1}),
        (StateCondition(item_exists=True),),
    )
