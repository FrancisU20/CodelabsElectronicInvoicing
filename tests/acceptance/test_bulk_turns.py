import json
from dataclasses import replace
from datetime import timedelta

import pytest

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.series.bulk_turns import guarded_hold, wake_after_conflict
from invoicing.application.series.series_counter import SeriesCounter
from invoicing.application.series.series_turns import ORDER_HOLD_MAX
from invoicing.application.series.series_updates import DELEGATED_TURN, hold_document
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_batch_order import RECEIVED, _mixed
from tests.acceptance.test_bulk_amplification import FIRST_NUMBER, _publisher, _successor
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_restore_orchestrator import RUN
from tests.acceptance.test_restore_series import _references, _restored
from tests.acceptance.test_series_turn import SERIES
from tests.acceptance.test_sign_invoice import SigningTestRig
from tests.acceptance.test_soap_dispatch import rig as rig
from tests.fakes.bulk_dispatch import LAST, advance_bulk
from tests.fakes.soap_receiver import reception_sequence

pytestmark = pytest.mark.arch("§7.1 §7.2 §7.4 §17 P-14 P-05")


@pytest.mark.parametrize("reverse", [True, False])
def test_contiguous_bulk_waits_leave_only_the_first_successor_polling(reverse: bool) -> None:
    signed, _, batch = _mixed(LAST, *map(_successor, range(1, 9)))
    series = signed.series
    bulk = _publisher(series)
    receiver = reception_sequence(signed, RECEIVED, RECEIVED)
    documents = tuple(row_document_id(batch.message.resource_id, index) for index in range(2, 11))
    waiting = documents[1:]
    tuple(map(series.start, reversed(waiting) if reverse else waiting))
    assert len(bulk.messages()) == len(waiting) + 1
    assert sum(delay > 0 for delay in bulk.delays()) == 1
    (parked,) = series.intents(documents[2])
    assert series.process(parked) == OutboxEffectOutcome.ALREADY_DONE
    assert (
        series.attributes(document_header_key(documents[2]))["fiscalStatus"]
        == FiscalStatus.ORDER_HOLD
    )
    tuple(map(lambda stage: advance_bulk(signed, documents[0]), range(3)))
    series.clock.advance(timedelta(seconds=1))
    tuple(map(lambda stage: advance_bulk(signed, documents[1]), range(3)))
    advance_bulk(signed, documents[2])
    assert series.attributes(SERIES.counter)["inFlightSeq"] == FIRST_NUMBER + 2
    assert receiver.receive.call_count == 2


def test_bulk_conflict_wakes_the_next_row_to_report_the_missing_number() -> None:
    later = json.dumps({**json.loads(LAST), "fechaEmision": "11/12/2026"})
    signed, _, batch = _mixed(later, _successor(1), _successor(2))
    series = signed.series
    first, second, third = (
        row_document_id(batch.message.resource_id, index) for index in range(2, 5)
    )
    receiver = reception_sequence(signed, RECEIVED)
    assert series.start(third) == OutboxEffectOutcome.APPLIED
    assert series.start(second) == OutboxEffectOutcome.RETRY
    tuple(map(lambda stage: advance_bulk(signed, first), range(3)))
    advance_bulk(signed, second)
    assert series.attributes(document_header_key(second))["fiscalStatus"] == FiscalStatus.CONFLICT
    series.clock.advance(ORDER_HOLD_MAX)
    (wake,) = tuple(
        key
        for key in series.intents(third)
        if series.attributes(key)["state"] == IntentStatus.PENDING
    )
    assert series.outbox.publish_pending(wake, SCOPE.environment)
    assert series.process(wake) == OutboxEffectOutcome.RETRY
    assert series.attributes(SERIES.counter)["openGap"] == FIRST_NUMBER + 1
    receiver.receive.assert_called_once()


def test_distant_bulk_gap_keeps_the_first_watcher_of_each_run() -> None:
    signed, _, batch = _mixed(_successor(3), _successor(4))
    series = signed.series
    first, second = (row_document_id(batch.message.resource_id, index) for index in (2, 3))
    assert series.start(first) == OutboxEffectOutcome.RETRY
    assert series.start(second) == OutboxEffectOutcome.APPLIED
    series.clock.advance(ORDER_HOLD_MAX)
    (watcher,) = series.intents(first)
    assert series.process(watcher) == OutboxEffectOutcome.RETRY
    assert series.attributes(SERIES.counter)["gapDocumentId"] == first


@pytest.mark.parametrize("race", ["cursor", "predecessor", "owner", "revision"])
def test_bulk_wait_cannot_commit_after_a_concurrent_change(race: str) -> None:
    signed, _, batch = _mixed(_successor(1), _successor(2))
    series = signed.series
    first, second = (row_document_id(batch.message.resource_id, index) for index in (2, 3))
    document = series.turns.load(DocumentProgress(SCOPE.target, second, 1))
    prepared = series.turns.prepare(document)
    assert prepared.retry_at is None
    changes = {
        "cursor": (SERIES.counter, StateChanges(increment={"turnVersion": 1})),
        "predecessor": (
            document_header_key(first),
            StateChanges(assign={"fiscalStatus": FiscalStatus.CONFLICT}),
        ),
        "owner": (SERIES.number(FIRST_NUMBER + 2), StateChanges(assign={"documentId": first})),
        "revision": (document_header_key(second), StateChanges(increment={"revision": 1})),
    }
    series.state.transact((StatePatch(*changes[race]),))
    with pytest.raises(PreconditionFailed):
        series.state.transact(prepared.operations)
    assert series.attributes(document_header_key(second))["fiscalStatus"] == FiscalStatus.ACCEPTED


def test_restored_cursor_rearms_a_waiting_bulk_row_once(rig: SigningTestRig) -> None:
    restored, ledger, recovery = _restored(rig)
    signed, _, batch = _mixed(_successor(1))
    document = row_document_id(batch.message.resource_id, 2)
    assert signed.series.start(document) == OutboxEffectOutcome.RETRY
    index = signed.series.state.get_strong(SERIES.number(FIRST_NUMBER + 1))
    header = signed.series.state.get_strong(document_header_key(document))
    assert index and header
    restored.state.transact((StatePut(index), StatePut(header)))
    assert recovery.apply(_references(restored), (ledger,)) == 1
    assert recovery.reconcile(RUN, ledger) == 1
    (wake,) = restored.intents(document)
    assert restored.attributes(wake)["state"] == IntentStatus.PENDING


@pytest.mark.parametrize(
    ("field", "value"),
    [("activationGeneration", 2), ("clientId", "another-client"), ("batchId", "another-batch")],
)
def test_bulk_wait_keeps_its_retry_across_context_boundaries(field: str, value: int | str) -> None:
    signed, _, batch = _mixed(_successor(1), _successor(2))
    series = signed.series
    first, second = (row_document_id(batch.message.resource_id, index) for index in (2, 3))
    series.state.transact(
        (StatePatch(document_header_key(first), StateChanges(assign={field: value})),)
    )
    assert series.start(second) == OutboxEffectOutcome.RETRY


def test_non_owner_of_a_bulk_number_does_not_delegate_its_wait() -> None:
    signed, _, batch = _mixed(_successor(1), _successor(2))
    series = signed.series
    first, second = (row_document_id(batch.message.resource_id, index) for index in (2, 3))
    owner = StatePatch(SERIES.number(FIRST_NUMBER + 2), StateChanges(assign={"documentId": first}))
    series.state.transact((owner,))
    assert series.start(second) == OutboxEffectOutcome.RETRY
    assert series.attributes(document_header_key(second))["fiscalStatus"] == FiscalStatus.ORDER_HOLD


def test_conflict_does_not_duplicate_the_active_gap_watcher() -> None:
    signed, _, batch = _mixed(LAST, _successor(1))
    series = signed.series
    bulk = _publisher(series)
    receiver = reception_sequence(signed)
    first, second = (row_document_id(batch.message.resource_id, index) for index in (2, 3))
    assert series.start(second) == OutboxEffectOutcome.RETRY
    (watcher,) = series.intents(second)
    advanced = StateChanges(assign={"lastDispatchedDate": "2026-12-11"})
    series.state.transact((StatePatch(SERIES.counter, advanced),))
    assert series.start(first) == OutboxEffectOutcome.APPLIED
    assert series.attributes(document_header_key(first))["fiscalStatus"] == FiscalStatus.CONFLICT
    assert series.intents(second) == (watcher,)
    series.clock.advance(ORDER_HOLD_MAX)
    assert series.process(watcher) == OutboxEffectOutcome.RETRY
    series.clock.advance(ORDER_HOLD_MAX)
    assert series.process(watcher) == OutboxEffectOutcome.RETRY
    assert series.attributes(SERIES.counter)["gapDocumentId"] == second
    assert bulk.delays().count(int(ORDER_HOLD_MAX.total_seconds())) == 3
    receiver.receive.assert_not_called()


@pytest.mark.parametrize("case", ["grant", "gap_owner", "revision"])
def test_guarded_hold_excludes_declared_cases(case: str) -> None:
    signed, _, batch = _mixed(_successor(1), _successor(2))
    series = signed.series
    identifier = row_document_id(batch.message.resource_id, 3)
    header = document_header_key(identifier)
    revision = 2 if case == "revision" else 1
    series.state.transact((StatePatch(header, StateChanges(assign={"revision": revision})),))
    document = series.turns.load(DocumentProgress(SCOPE.target, identifier, revision))
    stored = series.state.get_strong(SERIES.counter)
    assert document and stored
    candidate = replace(document, granted_signing=case == "grant")
    cursor = replace(
        SeriesCounter.read(stored), gap_document=identifier if case == "gap_owner" else None
    )
    hold = hold_document(candidate, 1000, series.observer)
    assert guarded_hold(series.state, candidate, cursor, hold) == ()


def test_predecessor_index_reassignment_rejects_the_wait() -> None:
    signed, _, batch = _mixed(_successor(1), _successor(2))
    series = signed.series
    identifier = row_document_id(batch.message.resource_id, 3)
    document = series.turns.load(DocumentProgress(SCOPE.target, identifier, 1))
    assert document
    prepared = series.turns.prepare(document)
    assert prepared.retry_at is None
    series.state.transact(
        (
            StatePatch(
                SERIES.number(FIRST_NUMBER + 1), StateChanges(assign={"documentId": identifier})
            ),
        )
    )
    with pytest.raises(PreconditionFailed):
        series.state.transact(prepared.operations)


@pytest.mark.parametrize("case", ["accepted", "absent"])
def test_conflict_wake_rejects_a_successor_that_changed_after_reading(case: str) -> None:
    signed, _, batch = _mixed(_successor(1), _successor(2))
    series = signed.series
    first, second = (row_document_id(batch.message.resource_id, index) for index in (2, 3))
    document = series.turns.load(DocumentProgress(SCOPE.target, first, 1))
    assert document
    index = SERIES.number(FIRST_NUMBER + 2)
    stored = series.state.get_strong(index)
    assert stored
    if case == "absent":
        series.state.transact((StateDelete(index),))
    guards = wake_after_conflict(series.state, document, series.clock.now())
    assert guards
    change = (
        StatePut(stored)
        if case == "absent"
        else StatePatch(
            document_header_key(second),
            StateChanges(assign={"fiscalStatus": FiscalStatus.ORDER_HOLD}),
        )
    )
    series.state.transact((change,))
    with pytest.raises(PreconditionFailed):
        series.state.transact(guards)


def test_conflict_wake_clears_the_delegation_marker() -> None:
    signed, _, batch = _mixed(_successor(1), _successor(2))
    series = signed.series
    first, second = (row_document_id(batch.message.resource_id, index) for index in (2, 3))
    document = series.turns.load(DocumentProgress(SCOPE.target, first, 1))
    assert document
    assert series.start(second) == OutboxEffectOutcome.APPLIED
    assert series.attributes(document_header_key(second))[DELEGATED_TURN] is True
    series.state.transact(wake_after_conflict(series.state, document, series.clock.now()))
    assert DELEGATED_TURN not in series.attributes(document_header_key(second))
