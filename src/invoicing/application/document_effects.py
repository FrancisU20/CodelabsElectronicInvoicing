from datetime import datetime
from secrets import randbits

from invoicing.application.admission.admission_records import batch_header_key, document_header_key
from invoicing.application.batch_counters import combine, transition
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import DUE_PARTITION, DUE_TIME, due_shard, epoch_ms
from invoicing.application.feed.feed_event_type import FeedEventType
from invoicing.application.feed.feed_keys import (
    feed_head,
)
from invoicing.application.feed.feed_publication import publication
from invoicing.application.feed.pending_feed import stage_events
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.domain.ulid import ULID_ENTROPY_BITS, encode_ulid
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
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
    fields = _event_fields(document, status, at)
    if missing_sequential is not None:
        fields["missingSequential"] = missing_sequential
    if error_code is not None:
        fields["errorCode"] = error_code
    if event_type is not None:
        fields["eventType"] = event_type
        return _append(store, document, (fields,), at)
    changes = (
        transition(store, document, status, error_code) if status != FiscalStatus.ACCEPTED else ()
    )
    if following is None:
        return *_append(store, document, (fields,), at), *changes
    successor, successor_status = following
    if successor.target != document.target or successor.identifier == document.identifier:
        raise ValueError("Grouped feed transitions require distinct documents in the same scope")
    events = fields, _event_fields(successor, successor_status, at)
    return (
        *_append(store, document, events, at),
        *combine(changes, transition(store, successor, successor_status)),
    )


def _event_fields(
    document: DocumentProgress, status: FiscalStatus, at: datetime
) -> dict[str, StateValue]:
    return {
        "eventId": encode_ulid(at, randbits(ULID_ENTROPY_BITS)),
        "documentId": document.identifier,
        "fiscalStatus": status,
        "revision": document.revision,
    }


def _append(
    store: StateStore,
    document: DocumentProgress,
    events: tuple[dict[str, StateValue], ...],
    at: datetime,
) -> tuple[StateOperation, ...]:
    if store.deferred_feed:
        return stage_events(store, document.target, events, at)
    head = feed_head(document.target)
    return publication(head, store.get_strong(head), events, at)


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
