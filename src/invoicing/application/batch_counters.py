from collections import Counter

from invoicing.application.admission.admission_records import batch_header_key, document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.batch_capacity import (
    CAPACITY,
    PENDING_ROWS,
    adjust,
    balance_patch,
)
from invoicing.application.document_progress import DocumentProgress
from invoicing.domain.batch_row import is_batch_row
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore

DUPLICATE = "DUPLICATE"
REJECTED = "REJECTED"
CLOSED = "CLOSED_WITHOUT_CORRECTION"
TERMINAL_STATES = frozenset(
    {
        FiscalStatus.AUTHORIZED,
        FiscalStatus.NOT_AUTHORIZED,
        FiscalStatus.CONFLICT,
        REJECTED,
        DUPLICATE,
        CLOSED,
        "VOIDED",
    }
)
SHARDS = 16
COUNTER = "COUNTER#"
ROW_STATE = "rowState"


def counts(store: StateStore, batch_id: str) -> dict[str, int]:
    partition = batch_header_key(batch_id).partition_key
    page = store.query_strong(
        StateRange(partition, COUNTER, COUNTER + "~"),
        limit=SHARDS * (len(FiscalStatus) + len(TERMINAL_STATES)),
    )
    if page.next_sort_key is not None:
        raise ValueError("Incomplete batch counters")
    totals: Counter[str] = Counter()

    def add(record: StateItem) -> None:
        value = record.attributes.get("count")
        if type(value) is not int or value < 0:
            raise ValueError("Invalid batch counter")
        totals[record.key.sort_key.split("#")[-1]] += value

    tuple(map(add, page.items))
    return dict(totals)


def counter(key: StateKey, status: str, delta: int = 1) -> StatePatch:
    shard = int(key.sort_key.split("#")[-1]) % SHARDS
    target = StateKey(key.partition_key, f"{COUNTER}{shard:02d}#{status}")
    return StatePatch(target, StateChanges(increment={"count": delta}))


def transition(
    store: StateStore, document: DocumentProgress, status: str, error: str | None = None
) -> tuple[StatePatch, ...]:
    if not is_batch_row(document.identifier):
        return ()
    header = store.get_strong(document_header_key(document.identifier))
    if header is None:
        raise ValueError("Missing batch document")
    return move_row(store, header, status, error)


def move_row(
    store: StateStore, header: StateItem, status: str, error: str | None = None
) -> tuple[StatePatch, ...]:
    match header.attributes:
        case {"batchId": str(batch), "batchPosition": int(position)}:
            key = StateKey(batch_header_key(batch).partition_key, f"ITEM#{position:05d}")
        case _:
            return ()
    record = store.get_strong(key)
    previous = record.attributes.get(ROW_STATE) if record else None
    if not isinstance(previous, str):
        raise ValueError("Missing batch row")
    if previous == status:
        return ()
    expected = StateCondition(
        equal={ROW_STATE: previous, "documentId": header.key.partition_key.split("#", 1)[1]}
    )
    changes = StateChanges(assign={ROW_STATE: status, **({"errorCode": error} if error else {})})
    writes = StatePatch(key, changes, (expected,)), counter(key, previous, -1), counter(key, status)
    delta = int(previous in TERMINAL_STATES) - int(status in TERMINAL_STATES)
    if store.isolate_bulk and delta:
        fields = header.attributes
        target = AdmissionTarget(
            str(fields["issuerId"]), FiscalEnvironment(str(fields["fiscalEnvironment"]))
        )
        return *writes, adjust(target, rows=delta)
    return writes


def combine(*groups: tuple[StatePatch, ...]) -> tuple[StatePatch, ...]:
    changes = [patch for group in groups for patch in group]
    deltas: Counter[StateKey] = Counter()

    def accumulate(patch: StatePatch) -> None:
        delta = patch.changes.increment.get(
            PENDING_ROWS if patch.key.sort_key == CAPACITY else "count"
        )
        if type(delta) is int:
            deltas[patch.key] += delta

    tuple(map(accumulate, changes))
    return (
        *(patch for patch in changes if patch.key not in deltas),
        *(
            balance_patch(key, rows=delta)
            if key.sort_key == CAPACITY
            else StatePatch(key, StateChanges(increment={"count": delta}))
            for key, delta in deltas.items()
            if delta or key.sort_key == CAPACITY
        ),
    )


def terminal_count(totals: dict[str, int]) -> int:
    return sum(totals.get(status, 0) for status in TERMINAL_STATES)


def counts_are_final(totals: dict[str, int], imported: int, total: int) -> bool:
    return imported == total == terminal_count(totals) == sum(totals.values())
