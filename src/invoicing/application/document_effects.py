from datetime import datetime
from secrets import randbits

from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.admission.admission_records import batch_header_key, document_header_key
from invoicing.application.batch_counters import combine, transition
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import DUE_PARTITION, DUE_TIME, due_shard, epoch_ms
from invoicing.application.feed.feed_event_type import FeedEventType
from invoicing.application.feed.feed_keys import (
    FEED_RETENTION,
    INITIAL_FEED_GENERATION,
    SNAPSHOT_PREFIX,
    feed_head,
)
from invoicing.domain.feed_sequence import encode_feed_sequence
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.domain.ulid import ULID_ENTROPY_BITS, encode_ulid
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.state.state_value import StateValue

ABSENT = StateCondition(item_exists=False)
INVOICE_OPERATION = "INVOICE"
IMPORT_OPERATION = "IMPORT"


def append_feed(
    store: StateStore,
    document: DocumentProgress,
    status: FiscalStatus,
    at: datetime,
    *,
    missing_sequential: int | None = None,
    following: tuple[DocumentProgress, FiscalStatus] | None = None,
    event_type: FeedEventType | None = None,
    error_code: str | None = None,
) -> tuple[StateOperation, ...]:
    head = feed_head(document.target)
    current = store.get_strong(head)
    previous = current.attributes.get("lastSeq") if current is not None else 0
    if type(previous) is not int:
        raise AdmissionError(UNAVAILABLE)
    sequence = previous + 1
    event, projection = _feed_records(
        document, status, at, sequence, missing_sequential, error_code
    )
    if event_type is not None:
        typed_event = StateItem(event.key, {**event.state_item.attributes, "eventType": event_type})
        return _advance_feed_head(head, current, previous, sequence), StatePut(
            typed_event, (ABSENT,)
        )
    first = event, projection
    changes = (
        transition(store, document, status, error_code) if status != FiscalStatus.ACCEPTED else ()
    )
    if following is None:
        return _advance_feed_head(head, current, previous, sequence), *first, *changes
    successor, successor_status = following
    if successor.target != document.target or successor.identifier == document.identifier:
        raise ValueError("Grouped feed transitions require distinct documents in the same scope")
    following_sequence = sequence + 1
    second = _feed_records(successor, successor_status, at, following_sequence, None)
    return (
        _advance_feed_head(head, current, previous, following_sequence),
        *first,
        *second,
        *combine(changes, transition(store, successor, successor_status)),
    )


def _feed_records(
    document: DocumentProgress,
    status: FiscalStatus,
    at: datetime,
    sequence: int,
    missing_sequential: int | None,
    error_code: str | None = None,
) -> tuple[StatePut, StatePut]:
    partition = feed_head(document.target).partition_key
    fields: dict[str, StateValue] = {
        "eventId": encode_ulid(at, randbits(ULID_ENTROPY_BITS)),
        "seq": sequence,
        **({"errorCode": error_code} if error_code else {}),
        "documentId": document.identifier,
        "fiscalStatus": status,
        "revision": document.revision,
        **({"missingSequential": missing_sequential} if missing_sequential is not None else {}),
    }
    event = StateItem(
        StateKey(partition, encode_feed_sequence(sequence)),
        {**fields, "expiresAt": int((at + FEED_RETENTION).timestamp())},
    )
    projection = StateItem(StateKey(partition, f"{SNAPSHOT_PREFIX}{document.identifier}"), fields)
    return StatePut(event, (ABSENT,)), StatePut(projection)


def _advance_feed_head(
    head: StateKey, current: StateItem | None, previous: int, sequence: int
) -> StateOperation:
    if current is None:
        return StatePut(
            StateItem(
                head,
                {
                    "lastSeq": sequence,
                    "feedGeneration": INITIAL_FEED_GENERATION,
                    "oldestAvailableSeq": 1,
                    "snapshotReady": True,
                },
            ),
            (ABSENT,),
        )
    generation = "feedGeneration"
    given = {generation: current.attributes[generation]} if generation in current.attributes else {}
    expected = given.get(generation, INITIAL_FEED_GENERATION)
    if type(expected) is not int or expected < 0:
        raise AdmissionError(UNAVAILABLE)
    fields = dict[str, StateValue](lastSeq=sequence)
    if previous == 0 and "snapshotReady" not in current.attributes:
        fields["snapshotReady"] = True
    condition = StateCondition(
        equal={"lastSeq": previous, **({generation: expected} if given else {})},
        absent=frozenset() if given else frozenset({generation}),
    )
    return StatePatch(head, StateChanges(assign=fields), (condition,))


def enqueue_turn(
    document: DocumentProgress,
    at: datetime,
    *,
    operation: str = INVOICE_OPERATION,
    intent_id: str | None = None,
) -> StatePut:
    if intent_id is None:
        intent_id = encode_ulid(at, randbits(ULID_ENTROPY_BITS))
    header = batch_header_key if operation == IMPORT_OPERATION else document_header_key
    record = StateItem(
        StateKey(header(document.identifier).partition_key, f"INTENT#{intent_id}"),
        {
            "intentId": intent_id,
            "issuerId": document.target.issuer_id,
            "resourceId": document.identifier,
            "fiscalEnvironment": document.target.environment,
            "revision": document.revision,
            "operation": operation,
            "state": IntentStatus.PENDING,
            DUE_PARTITION: due_shard(document.target.environment, intent_id),
            DUE_TIME: epoch_ms(at),
            "version": 0,
            "publishCount": 0,
        },
    )
    return StatePut(record, (ABSENT,))
