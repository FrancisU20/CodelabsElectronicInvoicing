from datetime import datetime

from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.feed.feed_entry import FeedEntry
from invoicing.application.feed.feed_keys import (
    FEED_RETENTION,
    INITIAL_FEED_GENERATION,
    SNAPSHOT_PREFIX,
)
from invoicing.domain.feed_sequence import encode_feed_sequence
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation
from invoicing.ports.state.state_value import StateValue

ABSENT = StateCondition(item_exists=False)


def publication(
    head: StateKey,
    current: StateItem | None,
    events: tuple[dict[str, StateValue], ...],
    at: datetime,
) -> tuple[StateOperation, ...]:
    previous = current.attributes.get("lastSeq") if current is not None else 0
    if type(previous) is not int or previous < 0 or not events:
        raise AdmissionError(UNAVAILABLE)
    records = tuple(
        _record(head, previous + index, fields, at) for index, fields in enumerate(events, 1)
    )
    snapshots = {projection.key: projection for _, projection in records if projection is not None}
    return (
        _advance_feed_head(head, current, previous, previous + len(events)),
        *(event for event, _ in records),
        *snapshots.values(),
    )


def _record(
    head: StateKey, sequence: int, fields: dict[str, StateValue], at: datetime
) -> tuple[StatePut, StatePut | None]:
    values: dict[str, StateValue] = {**fields, "seq": sequence}
    event = StateItem(
        StateKey(head.partition_key, encode_feed_sequence(sequence)),
        {**values, "expiresAt": int((at + FEED_RETENTION).timestamp())},
    )
    entry = FeedEntry.read(event)
    if "eventType" in fields:
        if entry.event_type is None:
            raise AdmissionError(UNAVAILABLE)
        return StatePut(event, (ABSENT,)), None
    projection = StateItem(
        StateKey(head.partition_key, f"{SNAPSHOT_PREFIX}{entry.document_id}"), values
    )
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
