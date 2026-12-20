from datetime import timedelta
from hashlib import sha256
from threading import Barrier, Event
from unittest.mock import patch

import pytest

from invoicing.application.admission.admission_records import batch_header_key, document_header_key
from invoicing.application.admission.admission_service import AFTER_RESERVATION
from invoicing.application.admission.admission_state import ADMISSION_TIMEOUT
from invoicing.application.admission.admission_sweep import AdmissionSweep
from invoicing.application.admission.batch_capacity import (
    CAPACITY_REVISION,
    OPEN_BATCHES,
    PENDING_ROWS,
    capacity_key,
)
from invoicing.application.batch_counters import combine, move_row
from invoicing.application.batches.batch_capacity_cutover import BatchCapacityCutover
from invoicing.application.batches.batch_lifecycle import BatchLifecycle
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.bulk_recovery_groups import BulkRecoveryGroups
from invoicing.ports.state.state_item import StateItem
from tests.acceptance.multi_issuer_load import admit, import_all
from tests.acceptance.test_batch_rows import materialize
from tests.acceptance.test_invoice_admission import BODY, SCOPE, _validate_invoice
from tests.fakes.batch_operations import post_batch, reconcile_batch
from tests.fakes.batch_rig import BATCH_BODY, BatchRig
from tests.fakes.import_rig import ImportRig

pytestmark = pytest.mark.arch("§4.1 §7.1 §7.4 §8")
GROUPS = BulkRecoveryGroups((sha256(SCOPE.issuer_id.encode()).hexdigest(), None, None, None))


def _stage(rig: BatchRig) -> BatchCapacityCutover:
    cutover = BatchCapacityCutover(rig.store, rig.journal, SCOPE.target, rig.clock)
    rig.store.transact((cutover.seed(),))
    rig.store.isolate_bulk = True
    rig.store.bulk_groups = GROUPS
    return cutover


def _row(rig: BatchRig, batch: str, position: int) -> StateItem:
    record = rig.store.get_strong(document_header_key(row_document_id(batch, position)))
    assert record
    return record


def _balance(rig: BatchRig) -> tuple[int, int, int]:
    record = rig.store.get_strong(capacity_key(SCOPE.target))
    assert record
    fields = record.attributes
    pending, opened, revision = (
        fields[PENDING_ROWS],
        fields[OPEN_BATCHES],
        fields[CAPACITY_REVISION],
    )
    assert type(pending) is int and type(opened) is int and type(revision) is int
    return pending, opened, revision


def test_authorization_during_cutover_invalidates_old_count_without_blocking_dispatch() -> None:
    rig = BatchRig()
    batch = admit(rig, Barrier(1), (0, SCOPE))
    import_all(rig, (batch,), Event())

    def authorize(position: int) -> None:
        header = _row(rig, batch.identifier, position)
        rig.store.transact(move_row(rig.store, header, FiscalStatus.AUTHORIZED))

    pending = (43, 337)
    tuple(
        map(
            authorize,
            (position for position in range(1, batch.size + 1) if position not in pending),
        )
    )
    cutover = _stage(rig)
    stale = cutover.activate(row_limit=2500, batch_limit=5)
    assert stale.changes.assign[PENDING_ROWS] == 2
    authorize(pending[0])
    assert _balance(rig) == (-1, 0, 1)
    assert post_batch(rig.service()).status_code == 429
    assert (
        InvoiceHandler(rig.service(), _validate_invoice).post(SCOPE, "sale", BODY).status_code
        == 202
    )
    with pytest.raises(PreconditionFailed):
        rig.store.transact((stale,))
    rig.store.transact((cutover.activate(row_limit=2500, batch_limit=5),))
    assert _balance(rig) == (1, 1, 2)
    authorize(pending[1])
    rig.clock.advance(timedelta(minutes=5))
    assert BatchLifecycle(rig.store, rig.objects, rig.clock).reconcile(
        batch_header_key(batch.identifier), SCOPE.environment
    )
    assert _balance(rig) == (0, 0, 4)


def test_offsetting_corrections_revoke_the_inventory_even_without_a_net_change() -> None:
    rig = ImportRig()
    materialize(rig)
    first, second = _row(rig, rig.batch_id, 1), _row(rig, rig.batch_id, 2)
    rig.store.transact(move_row(rig.store, first, FiscalStatus.NOT_AUTHORIZED))
    cutover = _stage(rig)
    stale = cutover.activate(row_limit=2, batch_limit=1)
    rig.store.transact(
        combine(
            move_row(rig.store, first, FiscalStatus.NUMBER_CLAIMED),
            move_row(rig.store, second, FiscalStatus.AUTHORIZED),
        )
    )
    assert _balance(rig) == (0, 0, 1)
    with pytest.raises(PreconditionFailed):
        rig.store.transact((stale,))
    assert cutover.inventory() == (1, 1)


def test_suspension_keeps_replays_and_requires_a_fresh_count_before_reopening() -> None:
    rig = BatchRig()
    body = BATCH_BODY.replace("daily", "último")
    accepted = post_batch(rig.service(), body=body)
    assert accepted.status_code == 202
    cutover = _stage(rig)
    with pytest.raises(PreconditionFailed):
        rig.store.transact((cutover.seed(),))
    first = cutover.activate(row_limit=4, batch_limit=2)
    rig.store.transact((first,))
    assert _balance(rig) == (2, 1, 1)
    rig.store.transact((cutover.suspend(),))
    assert post_batch(rig.service(), body=body).body == accepted.body
    assert post_batch(rig.service(), "another").status_code == 429
    with pytest.raises(PreconditionFailed):
        rig.store.transact((first,))
    rig.store.transact((cutover.activate(row_limit=4, batch_limit=2),))
    assert post_batch(rig.service(), "another").status_code == 202
    assert _balance(rig) == (4, 2, 4)


def test_uncommitted_owner_is_counted_until_abandonment() -> None:
    rig = BatchRig()
    rig.interrupt(AFTER_RESERVATION)
    cutover = _stage(rig)
    assert cutover.inventory() == (2, 1)
    rig.clock.advance(ADMISSION_TIMEOUT + timedelta(milliseconds=1))
    assert reconcile_batch(rig)
    rig.store.transact((cutover.activate(row_limit=2, batch_limit=1),))
    assert _balance(rig) == (0, 0, 2)


def test_counter_discrepancy_cannot_open_capacity() -> None:
    rig = ImportRig()
    materialize(rig)
    cutover = _stage(rig)
    with (
        patch("invoicing.application.batches.batch_capacity_cutover.counts", return_value={}),
        pytest.raises(ValueError, match="Inconsistent batch counters"),
    ):
        cutover.activate(row_limit=2, batch_limit=1)
    assert _balance(rig) == (0, 0, 0)


def test_missing_decision_is_accepted_only_after_verified_batch_retention() -> None:
    rig = ImportRig()
    materialize(rig)

    def authorize(position: int) -> None:
        header = _row(rig, rig.batch_id, position)
        rig.store.transact(move_row(rig.store, header, FiscalStatus.AUTHORIZED))

    tuple(map(authorize, (1, 2)))
    rig.clock.advance(timedelta(minutes=5))
    assert BatchLifecycle(rig.store, rig.objects, rig.clock).reconcile(
        batch_header_key(rig.batch_id), SCOPE.environment
    )
    cutover = _stage(rig)
    with (
        patch.object(rig.journal, "decision", return_value=None),
        pytest.raises(ValueError, match="Mismatched batch decision"),
    ):
        cutover.inventory()
    rig.clock.advance(timedelta(days=100))
    sweep = AdmissionSweep(rig.objects, rig.store, rig.clock.now())
    sweep.scan(SCOPE.environment, "", lambda: True)
    assert sweep.deleted == 2 and cutover.inventory() == (0, 0)


def test_renewing_suspension_fences_an_unapplied_activation_across_rollback() -> None:
    rig = ImportRig()
    cutover = _stage(rig)
    abandoned = cutover.activate(row_limit=4, batch_limit=2)
    rig.store.transact((cutover.suspend(),))
    rig.store.isolate_bulk = False
    rig.store.bulk_groups = BulkRecoveryGroups()
    assert (
        post_batch(rig.service(), "legacy", BATCH_BODY.replace("daily", "legacy")).status_code
        == 202
    )
    rig.store.isolate_bulk = True
    rig.store.bulk_groups = GROUPS
    with pytest.raises(PreconditionFailed):
        rig.store.transact((abandoned,))
    rig.store.transact((cutover.activate(row_limit=4, batch_limit=2),))
    assert _balance(rig) == (4, 2, 2)
    assert (
        post_batch(rig.service(), "third", BATCH_BODY.replace("daily", "third")).status_code == 429
    )
