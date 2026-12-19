from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest

from invoicing.adapters.dynamodb.state_codec import key_fields, read_item, serialize
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.document_effects import append_feed
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import due_shard
from invoicing.application.due_reconciler import DueReconciler
from invoicing.application.feed.change_feed import ChangeFeed
from invoicing.application.feed.feed_event_type import FeedEventType
from invoicing.application.feed.feed_keys import feed_head
from invoicing.application.feed.feed_projector import LEASE, FeedProjector
from invoicing.application.feed.pending_feed import GROUP, pending_partition
from invoicing.composition.outbox import handler
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_page import StatePage
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from tests.acceptance.test_restore_orchestrator import POINT
from tests.acceptance.test_restore_table import (
    DESTINATION,
    SOURCE,
    _client,
    _protected_destination,
)
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore

pytestmark = pytest.mark.arch("§4.1 §6.1 §7.4 §17 P-11")
NOW = datetime(2026, 12, 1, tzinfo=UTC)
ENVIRONMENT = FiscalEnvironment.CERTIFICATION
TARGET = AdmissionTarget("synthetic", ENVIRONMENT)
FIRST = DocumentProgress(TARGET, "first", 1)
SECOND = DocumentProgress(TARGET, "second", 1)
ACCEPTED = FiscalStatus.ACCEPTED


def _feed(store: MemoryStateStore) -> ChangeFeed:
    return ChangeFeed(store, MemoryClock(NOW), bytes(range(32)))


def _pending(store: MemoryStateStore) -> tuple[StateItem, ...]:
    return store.query_strong(
        StateRange(pending_partition(TARGET), GROUP, GROUP + "~"), limit=100
    ).items


def test_deferred_feed_isolates_documents_and_rejects_a_stale_tail() -> None:
    store = MemoryStateStore(deferred_feed=True)
    before = append_feed(store, FIRST, ACCEPTED, NOW)
    competing = append_feed(store, FIRST, ACCEPTED, NOW)
    independent = append_feed(store, SECOND, ACCEPTED, NOW)
    store.transact(before)
    store.transact(independent)
    with pytest.raises(PreconditionFailed):
        store.transact(competing)
    assert not _feed(store).changes(TARGET, None, 10).entries
    assert len(_pending(store)) == 2


def test_projected_pair_preserves_order_snapshot_and_notice_under_clock_skew() -> None:
    store = MemoryStateStore(deferred_feed=True)
    projector = FeedProjector(store, MemoryClock(NOW))
    store.transact(append_feed(store, FIRST, ACCEPTED, NOW))
    store.transact(append_feed(store, SECOND, ACCEPTED, NOW))
    earlier = NOW - timedelta(seconds=10)
    store.transact(
        append_feed(
            store,
            FIRST,
            FiscalStatus.NUMBER_CLAIMED,
            earlier,
            following=(SECOND, FiscalStatus.ORDER_HOLD),
        )
    )
    store.transact(
        append_feed(
            store,
            SECOND,
            FiscalStatus.ORDER_HOLD,
            earlier,
            event_type=FeedEventType.DELIVERY_DEFERRED,
        )
    )
    pending = _pending(store)
    assert (
        tuple(
            read_item(
                {
                    **key_fields(record.key),
                    **{name: serialize(value) for name, value in record.attributes.items()},
                }
            )
            for record in pending
        )
        == pending
    )
    key = pending[-1].key
    assert projector.project(key, FiscalEnvironment.PRODUCTION) == 0
    assert projector.project(key, ENVIRONMENT) == 5
    assert projector.project(key, ENVIRONMENT) == 0
    feed = _feed(store)
    changes = feed.changes(TARGET, None, 10).entries
    assert [entry.sequence for entry in changes] == [1, 2, 3, 4, 5]
    assert [entry.document_id for entry in changes[2:]] == ["first", "second", "second"]
    assert changes[-1].event_type == FeedEventType.DELIVERY_DEFERRED
    assert {entry.sequence for entry in feed.snapshot(TARGET, None, 10).entries} == {3, 4}


def test_projection_leaves_an_indivisible_pair_for_the_next_block() -> None:
    store = MemoryStateStore(deferred_feed=True)

    def insert(position: int) -> None:
        document = DocumentProgress(TARGET, str(position), 1)
        store.transact(append_feed(store, document, ACCEPTED, NOW))

    tuple(map(insert, range(30)))
    store.transact(
        append_feed(store, FIRST, ACCEPTED, NOW, following=(SECOND, FiscalStatus.ORDER_HOLD))
    )
    store.transact(
        append_feed(
            store,
            FIRST,
            ACCEPTED,
            NOW + timedelta(seconds=1),
            following=(SECOND, FiscalStatus.ORDER_HOLD),
        )
    )
    projector = FeedProjector(store, MemoryClock(NOW))
    assert projector.project(_pending(store)[0].key, ENVIRONMENT) == 32
    (remaining,) = _pending(store)
    assert projector.project(remaining.key, ENVIRONMENT) == 2
    assert len(_feed(store).changes(TARGET, None, 100).entries) == 34


def test_rotated_generation_fences_stale_writer_and_retries_without_gaps() -> None:
    store = MemoryStateStore(deferred_feed=True)
    clock = MemoryClock(NOW)
    store.transact(append_feed(store, FIRST, ACCEPTED, NOW))
    key = _pending(store)[0].key
    projector = FeedProjector(store, clock)
    store.transact((StatePut(StateItem(feed_head(TARGET), {"lastSeq": 0, "feedGeneration": 1})),))
    current = store.query_strong

    def rotate(key_range: StateRange, *, limit: int, after: str | None = None) -> StatePage:
        store.transact(
            (StatePut(StateItem(feed_head(TARGET), {"lastSeq": 0, "feedGeneration": 2})),)
        )
        return current(key_range, limit=limit, after=after)

    with patch.object(store, "query_strong", side_effect=rotate):
        assert projector.project(key, ENVIRONMENT) == 0
    assert len(_pending(store)) == 1
    clock.advance(timedelta(minutes=1))
    assert projector.project(key, ENVIRONMENT) == 1
    assert _feed(store).changes(TARGET, None, 1).entries[0].sequence == 1


def test_missing_predecessor_in_query_blocks_publication_until_reconciliation() -> None:
    store = MemoryStateStore(deferred_feed=True)
    clock = MemoryClock(NOW)
    store.transact(append_feed(store, FIRST, ACCEPTED, NOW))
    store.transact(append_feed(store, FIRST, FiscalStatus.NUMBER_CLAIMED, NOW))
    earlier, later = _pending(store)
    with patch.object(store, "query_strong", return_value=StatePage((later,), None)):
        assert FeedProjector(store, clock).project(later.key, ENVIRONMENT) == 0
    reconciler = DueReconciler(store, Mock(), Mock(), clock)
    shard = due_shard(ENVIRONMENT, earlier.key.sort_key)
    assert reconciler.reconcile_shard(ENVIRONMENT, shard) == (0, None)
    clock.advance(timedelta(minutes=1))
    assert reconciler.reconcile_shard(ENVIRONMENT, shard) == (1, None)
    assert not _pending(store)
    assert len(_feed(store).changes(TARGET, None, 10).entries) == 2


def test_stream_replays_a_group_once() -> None:
    store = MemoryStateStore(deferred_feed=True)
    store.transact(append_feed(store, FIRST, ACCEPTED, NOW))
    key = _pending(store)[0].key
    runtime = Mock(store=store, clock=MemoryClock(NOW), environment=ENVIRONMENT)
    with patch("invoicing.composition.outbox._publisher", return_value=(runtime, Mock())):
        assert handler(
            {
                "Records": [
                    {
                        "eventName": "INSERT",
                        "dynamodb": {
                            "SequenceNumber": "1",
                            "Keys": {"PK": {"S": key.partition_key}, "SK": {"S": key.sort_key}},
                        },
                    }
                ]
            },
            None,
        ) == {"batchItemFailures": []}
    assert not _pending(store)
    assert len(_feed(store).changes(TARGET, None, 10).entries) == 1


def test_writer_reads_the_head_only_after_acquiring_the_lease() -> None:
    store = MemoryStateStore(deferred_feed=True)
    clock = MemoryClock(NOW)
    store.transact(append_feed(store, FIRST, ACCEPTED, NOW))
    key = _pending(store)[0].key
    original = store.get_strong

    def inspect(record: StateKey) -> StateItem | None:
        if record == feed_head(TARGET):
            assert original(StateKey(key.partition_key, LEASE)) is not None
        return original(record)

    with patch.object(store, "get_strong", side_effect=inspect):
        assert FeedProjector(store, clock).project(key, ENVIRONMENT) == 1


def test_replaced_lease_cannot_commit_or_remove_the_new_owner() -> None:
    store = MemoryStateStore(deferred_feed=True)
    store.transact(append_feed(store, FIRST, ACCEPTED, NOW))
    key = _pending(store)[0].key
    writer = StateKey(key.partition_key, LEASE)
    current = store.query_strong

    def replace_owner(key_range: StateRange, *, limit: int, after: str | None = None) -> StatePage:
        lease = store.get_strong(writer)
        assert lease
        store.transact((StatePut(StateItem(writer, {**lease.attributes, "owner": "next"})),))
        return current(key_range, limit=limit, after=after)

    with patch.object(store, "query_strong", side_effect=replace_owner):
        assert FeedProjector(store, MemoryClock(NOW)).project(key, ENVIRONMENT) == 0
    assert store.get_strong(writer) and store.get_strong(key)
    assert store.get_strong(feed_head(TARGET)) is None


@pytest.mark.parametrize("limit,first", [(100, 33), (99, 31)])
def test_projection_reserves_writer_check_without_splitting_a_pair(limit: int, first: int) -> None:
    store = MemoryStateStore(deferred_feed=True, transaction_limit=limit)

    def submit(position: int) -> None:
        document = DocumentProgress(TARGET, str(position), 1)
        store.transact(append_feed(store, document, ACCEPTED, NOW))

    tuple(map(submit, range(31)))
    store.transact(
        append_feed(
            store,
            FIRST,
            ACCEPTED,
            NOW + timedelta(seconds=1),
            following=(SECOND, FiscalStatus.ORDER_HOLD),
        )
    )
    projector = FeedProjector(store, MemoryClock(NOW))
    assert projector.project(_pending(store)[0].key, ENVIRONMENT) == first
    remaining = _pending(store)
    assert sum(projector.project(group.key, ENVIRONMENT) for group in remaining) == 33 - first
    assert len(_feed(store).changes(TARGET, None, 100).entries) == 33


def test_rehearsal_projector_checks_generation_on_claim_and_publication() -> None:
    store = MemoryStateStore(deferred_feed=True)
    store.transact(append_feed(store, FIRST, ACCEPTED, NOW))
    (group,) = _pending(store)
    encoded = {
        **key_fields(group.key),
        **{field: serialize(value) for field, value in group.attributes.items()},
    }
    client = _client("")
    recovery = _protected_destination(client, MemoryObjectStore())
    recovery.validate(SOURCE, DESTINATION, POINT)
    destination = recovery.state(DESTINATION)
    client.get_item.side_effect = [{"Item": encoded}, {}]
    client.query.return_value = {"Items": [encoded]}
    assert FeedProjector(destination, MemoryClock(NOW)).project(group.key, ENVIRONMENT) == 1
    claim, publication = client.transact_write_items.call_args_list
    actions = publication.kwargs["TransactItems"]
    assert claim.kwargs["TransactItems"][-1]["ConditionCheck"] == actions[-1]["ConditionCheck"]
    assert any(action.get("Delete", {}).get("Key") == key_fields(group.key) for action in actions)
