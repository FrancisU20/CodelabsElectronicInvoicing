from datetime import datetime
from secrets import randbits

from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import DUE_PARTITION, DUE_TIME, due_shard, epoch_ms
from invoicing.domain.feed_sequence import encode_feed_sequence
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.domain.ulid import ULID_ENTROPY_BITS, encode_ulid
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation, StateStore

ABSENT = StateCondition(item_exists=False)
INVOICE_OPERATION = "INVOICE"


def append_feed(
    store: StateStore,
    document: DocumentProgress,
    status: FiscalStatus,
    at: datetime,
    *,
    missing_sequential: int | None = None,
) -> tuple[StateOperation, StateOperation]:
    partition = f"FEED#{document.target.environment}#{document.target.issuer_id}"
    head = StateKey(partition, "HEAD")
    current = store.get_strong(head)
    previous = current.attributes.get("lastSeq") if current is not None else 0
    if type(previous) is not int:
        raise AdmissionError(UNAVAILABLE)
    condition = ABSENT if current is None else StateCondition(equal={"lastSeq": previous})
    sequence = previous + 1
    event = StateItem(
        StateKey(partition, encode_feed_sequence(sequence)),
        {
            "eventId": encode_ulid(at, randbits(ULID_ENTROPY_BITS)),
            "seq": sequence,
            "documentId": document.identifier,
            "fiscalStatus": status,
            "revision": document.revision,
            **({"missingSequential": missing_sequential} if missing_sequential is not None else {}),
        },
    )
    return StatePut(StateItem(head, {"lastSeq": sequence}), (condition,)), StatePut(
        event, (ABSENT,)
    )


def enqueue_turn(
    document: DocumentProgress, at: datetime, *, operation: str = INVOICE_OPERATION
) -> StatePut:
    intent_id = encode_ulid(at, randbits(ULID_ENTROPY_BITS))
    record = StateItem(
        StateKey(f"DOC#{document.identifier}", f"INTENT#{intent_id}"),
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
