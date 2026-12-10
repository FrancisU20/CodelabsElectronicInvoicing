from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.due_cursor import DueCursor
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.state.state_value import StateScalar, StateValue
from invoicing.ports.write_conflict import WriteConflict

pytestmark = pytest.mark.arch("§7.1")


def test_due_index_query_returns_only_sparse_items_up_to_now(state_store: StateStore) -> None:
    shard = "DUE#CERTIFICATION#01"
    pending = StateKey("ADMISSION#pending", "STATE")
    intent = StateKey("DOC#example", "INTENT#due")
    records = (
        StateItem(pending, {"state": "PENDING", "dueShard": shard, "dueAt": 10}),
        StateItem(intent, {"state": "PUBLISHED", "dueShard": shard, "dueAt": 20}),
        StateItem(StateKey("ADMISSION#later", "STATE"), {"dueShard": shard, "dueAt": 21}),
        StateItem(StateKey("ADMISSION#active", "STATE"), {"state": "ACTIVE", "dueShard": shard}),
        StateItem(StateKey("DOC#example", "INTENT#done"), {"state": "DONE", "dueAt": 10}),
        StateItem(
            StateKey("ADMISSION#other", "STATE"), {"dueShard": "DUE#CERTIFICATION#02", "dueAt": 10}
        ),
    )
    state_store.transact(tuple(StatePut(record) for record in records))

    page = state_store.query_due(shard, 20, None)

    assert page.keys == (pending, intent)
    assert page.cursor is None
    assert state_store.query_due(shard, 20, DueCursor(10, pending)).keys == (intent,)


def test_transact_failing_condition_preserves_every_item(state_store: StateStore) -> None:
    reserve = StateItem(StateKey("ISSUER#demo", "EXT#fixture"), {"ownerAdmissionKey": "winner"})
    header_key = StateKey("DOC#other", "HEADER")
    state_store.transact((StatePut(reserve),))
    with pytest.raises(PreconditionFailed):
        state_store.transact(
            (
                StatePut(StateItem(header_key, {"fiscalStatus": "ACCEPTED"})),
                StateDelete(reserve.key, (StateCondition(equal={"ownerAdmissionKey": "other"}),)),
            )
        )

    assert (state_store.get_strong(header_key), state_store.get_strong(reserve.key)) == (
        None,
        reserve,
    )


@pytest.mark.arch("§4.1")
def test_transact_conditional_reservation_accepts_only_the_owner(state_store: StateStore) -> None:
    key = StateKey("ISSUER#demo", "EXT#race")
    ready = Barrier(2, timeout=10)

    def reserve(owner: str) -> str | None:
        owned = StateItem(key, {"ownerAdmissionKey": owner, "resourceId": owner})
        conditions = (
            StateCondition(item_exists=False),
            StateCondition(equal={"ownerAdmissionKey": owner, "resourceId": owner}),
        )
        ready.wait()
        try:
            state_store.transact((StatePut(owned, conditions),))
        except PreconditionFailed:
            return None
        state_store.transact((StatePut(owned, conditions),))
        return owner

    with ThreadPoolExecutor(max_workers=2) as executor:
        winners = tuple(filter(None, executor.map(reserve, ("first", "second"))))

    stored = state_store.get_strong(key)
    assert stored is not None
    assert winners == (stored.attributes["ownerAdmissionKey"],)


@pytest.mark.arch("§7.2")
def test_transact_matches_turn_and_atomically_increments_and_releases(
    state_store: StateStore,
) -> None:
    turn_key = StateKey("SERIES#demo", "COUNTER")
    evidence_key = StateKey("DOC#demo", "ATTEMPT#current")
    state_store.transact(
        (
            StatePut(StateItem(turn_key, {"turnVersion": 4, "inFlightAttemptId": "current"})),
            StatePut(StateItem(evidence_key, {"recorded": True})),
        )
    )
    state_store.transact(
        (
            StateCheck(evidence_key, (StateCondition(equal={"recorded": True}),)),
            StatePatch(
                turn_key,
                StateChanges(
                    assign={"nextToDispatch": 10},
                    remove=frozenset({"inFlightAttemptId"}),
                    increment={"turnVersion": 1},
                ),
                (StateCondition(equal={"turnVersion": 4, "inFlightAttemptId": "current"}),),
            ),
        )
    )

    assert state_store.get_strong(turn_key) == StateItem(
        turn_key, {"turnVersion": 5, "nextToDispatch": 10}
    )


def test_transact_duplicate_targets_rejects_without_writing(state_store: StateStore) -> None:
    key = StateKey("DOC#demo", "HEADER")
    with pytest.raises(ValueError):
        state_store.transact((StatePut(StateItem(key, {})), StateDelete(key)))

    assert state_store.get_strong(key) is None


def test_transact_invalid_increment_rolls_back_other_operations(state_store: StateStore) -> None:
    count_key = StateKey("BATCH#demo", "COUNTER#0")
    row_key = StateKey("BATCH#demo", "ITEM#1")
    counter = StateItem(count_key, {"completed": True})
    state_store.transact((StatePut(counter),))

    with pytest.raises(ValueError):
        state_store.transact(
            (
                StatePut(StateItem(row_key, {"rowState": "DONE"})),
                StatePatch(count_key, StateChanges(increment={"completed": 1})),
            )
        )

    assert (state_store.get_strong(row_key), state_store.get_strong(count_key)) == (None, counter)


def test_transact_attribute_absent_condition_rejects_explicit_null(state_store: StateStore) -> None:
    key = StateKey("SERIES#demo", "COUNTER")
    original = StateItem(key, {"inFlightSeq": None})
    state_store.transact((StatePut(original),))

    with pytest.raises(PreconditionFailed):
        state_store.transact(
            (
                StatePatch(
                    key,
                    StateChanges(assign={"inFlightSeq": 1}),
                    (StateCondition(absent=frozenset({"inFlightSeq"})),),
                ),
            )
        )

    assert state_store.get_strong(key) == original


def test_get_strong_input_and_read_snapshots_do_not_mutate_storage(state_store: StateStore) -> None:
    key = StateKey("DOC#demo", "HEADER")
    metadata: list[StateValue] = ["original"]
    state_store.transact((StatePut(StateItem(key, {"meta": metadata})),))
    metadata.append("caller")
    stored = state_store.get_strong(key)
    assert stored is not None
    stored.attributes["meta"] = ["reader"]

    assert state_store.get_strong(key) == StateItem(key, {"meta": ["original"]})


@pytest.mark.arch("§6.1")
def test_query_strong_reads_inclusive_ordered_pages_for_requested_partition(
    state_store: StateStore,
) -> None:
    requested = "FEED#certification#demo"
    state_store.transact(
        tuple(
            StatePut(StateItem(StateKey(partition_key, sort_key), {}))
            for partition_key, sort_key in (
                (requested, "SEQ#0003"),
                (requested, "SEQ#0001"),
                (requested, "SEQ#0004"),
                ("FEED#production#demo", "SEQ#0002"),
                (requested, "HEAD"),
            )
        )
    )
    key_range = StateRange(requested, "SEQ#0001", "SEQ#0003")
    first_page = state_store.query_strong(key_range, limit=1)
    second_page = state_store.query_strong(key_range, limit=2, after=first_page.next_sort_key)

    assert tuple(entry.key.sort_key for entry in first_page.items + second_page.items) == (
        "SEQ#0001",
        "SEQ#0003",
    )
    assert first_page.next_sort_key == "SEQ#0001"
    assert second_page.next_sort_key is None


def test_transact_condition_check_leaves_checked_item_unchanged(state_store: StateStore) -> None:
    checked = StateItem(StateKey("DOC#demo", "ATTEMPT#current"), {"recorded": True})
    written_key = StateKey("DOC#demo", "HEADER")
    state_store.transact((StatePut(checked),))
    state_store.transact(
        (
            StateCheck(checked.key, (StateCondition(equal={"recorded": True}),)),
            StatePut(StateItem(written_key, {"fiscalStatus": "SIGNED"})),
        )
    )

    assert state_store.get_strong(checked.key) == checked


def test_transact_patch_missing_item_creates_it_with_initialized_counter(
    state_store: StateStore,
) -> None:
    key = StateKey("BATCH#demo", "COUNTER#0#DONE")
    state_store.transact((StatePatch(key, StateChanges(increment={"completed": 1})),))

    assert state_store.get_strong(key) == StateItem(key, {"completed": 1})


@pytest.mark.parametrize(("stored", "expected"), [(True, 1), (1, True)])
def test_transact_equal_condition_distinguishes_boolean_from_number(
    state_store: StateStore, stored: StateScalar, expected: StateScalar
) -> None:
    original = StateItem(StateKey("SERIES#demo", "COUNTER"), {"frozen": stored})
    state_store.transact((StatePut(original),))

    with pytest.raises(PreconditionFailed):
        state_store.transact(
            (
                StatePatch(
                    original.key,
                    StateChanges(assign={"owner": "other"}),
                    (StateCondition(equal={"frozen": expected}),),
                ),
            )
        )

    assert state_store.get_strong(original.key) == original


def test_transact_more_than_100_operations_rejects_without_writing(
    state_store: StateStore,
) -> None:
    operations = tuple(
        StatePut(StateItem(StateKey("BATCH#demo", f"ITEM#{position}"), {}))
        for position in range(1, 102)
    )
    with pytest.raises(ValueError):
        state_store.transact(operations)

    assert state_store.get_strong(StateKey("BATCH#demo", "ITEM#1")) is None


@pytest.mark.arch("§6.2")
def test_transact_write_conflict_applies_nothing_and_retry_succeeds(
    state_store_conflicts: tuple[StateStore, Callable[[int], None]],
) -> None:
    store, arm = state_store_conflicts
    reservation = StateItem(StateKey("ISSUER#demo", "EXT#retry"), {"ownerAdmissionKey": "demo"})
    header = StateItem(StateKey("DOC#demo", "HEADER"), {"fiscalStatus": "ADMISSION_PENDING"})
    absent = (StateCondition(item_exists=False),)
    operations = (StatePut(reservation, absent), StatePut(header, absent))
    arm(1)

    with pytest.raises(WriteConflict):
        store.transact(operations)

    assert (store.get_strong(reservation.key), store.get_strong(header.key)) == (None, None)
    store.transact(operations)
    assert (store.get_strong(reservation.key), store.get_strong(header.key)) == (
        reservation,
        header,
    )

    arm(1)
    with pytest.raises(WriteConflict):
        store.transact(operations)
    assert (store.get_strong(reservation.key), store.get_strong(header.key)) == (
        reservation,
        header,
    )
