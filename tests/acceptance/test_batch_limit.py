from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from json import loads
from unittest.mock import Mock, patch

import pytest

from invoicing.adapters.dynamodb.dynamo_state_store import DynamoStateStore
from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.admission_service import AFTER_ANCHOR, AFTER_RESERVATION
from invoicing.application.admission.admission_state import ADMISSION_TIMEOUT
from invoicing.application.admission.batch_capacity import (
    PENDING_ROWS,
    ROW_LIMIT,
    capacity_key,
    reservation,
)
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.bulk_recovery_groups import GROUP_COUNT, BulkRecoveryGroups
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_invoice_admission import BODY, SCOPE, _validate_invoice
from tests.acceptance.test_restore_admissions import PROFILE
from tests.acceptance.test_restore_references import _recover
from tests.fakes.batch_operations import import_intents, post_batch, reconcile_batch
from tests.fakes.batch_rig import BATCH_BODY, BatchRig
from tests.fakes.manifest_rig import ManifestRig
from tests.integration.batch_load import LoadRun, manifest

pytestmark = pytest.mark.arch("§4.1 §6.2 §7.4 §17 P-15")
LOAD = LoadRun("synthetic", ("001", "002", "003", "004"), 1, "10/12/2026")
LIMIT = "invoicing.application.admission.admission_service.BATCH_MAX_ROWS"


def test_manifest_accepts_five_hundred_rows() -> None:
    batch = ManifestRig(manifest(LOAD, 500))
    assert post_batch(batch.service(), body=batch.body).status_code == 202


@pytest.mark.parametrize("interrupted", [False, True])
def test_oversized_manifest_cannot_start_or_resume_admission(interrupted: bool) -> None:
    batch = ManifestRig(manifest(LOAD, 501))
    if interrupted:
        with patch(LIMIT, 10_000), pytest.raises(InjectedFault):
            post_batch(batch.service(AFTER_ANCHOR), body=batch.body)
    before = tuple(batch.objects.versions(""))
    rejected = post_batch(batch.service(), body=batch.body)
    assert rejected.status_code == 400 and loads(rejected.body)["code"] == "INVALID_REQUEST"
    assert tuple(batch.objects.versions("")) == before
    assert not batch.store.snapshot()


def test_historical_manifest_replays_after_restore_with_either_key() -> None:
    batch = ManifestRig(manifest(LOAD, 501))
    batch.store.transact((StatePut(PROFILE),))
    before = batch.store.snapshot()
    with patch(LIMIT, 10_000):
        original = post_batch(batch.service(), body=batch.body)
    assert original.status_code == 202
    _recover(batch, before)
    same = post_batch(batch.service(), body=batch.body)
    fresh = post_batch(batch.service(), "fresh", batch.body)
    assert all(
        replay.status_code == 202
        and replay.headers["Idempotent-Replay"] == "true"
        and loads(replay.body)["id"] == loads(original.body)["id"]
        for replay in (same, fresh)
    )


def test_historical_losing_anchor_replays_the_committed_owner() -> None:
    batch = ManifestRig(manifest(LOAD, 501))
    with patch(LIMIT, 10_000):
        with pytest.raises(InjectedFault):
            post_batch(batch.service(AFTER_ANCHOR), body=batch.body)
        winner = post_batch(batch.service(), "winner", batch.body)
    replay = post_batch(batch.service(), body=batch.body)
    assert winner.status_code == replay.status_code == 202
    assert replay.headers["Idempotent-Replay"] == "true"
    assert loads(replay.body)["id"] == loads(winner.body)["id"]


@pytest.mark.parametrize(("rows", "batches"), [(3, 2), (4, 1)])
def test_capacity_rejects_only_new_batches_of_the_saturated_issuer(rows: int, batches: int) -> None:
    rig = BatchRig()
    other = replace(SCOPE, issuer_id="issuer-other", client_id="client-other")
    rig.enable_capacity(SCOPE, rows=rows, batches=batches)
    rig.enable_capacity(other, rows=rows, batches=batches)
    service = rig.service()
    accepted = post_batch(service)
    assert accepted.status_code == 202
    body = BATCH_BODY.replace("daily", "nightly")
    blocked = post_batch(service, "night", body, scope=replace(SCOPE, client_id="another-client"))
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0
    assert post_batch(service).body == accepted.body
    assert post_batch(service, scope=other).status_code == 202
    assert InvoiceHandler(service, _validate_invoice).post(SCOPE, "sale", BODY).status_code == 202


def test_last_capacity_cannot_be_reserved_twice_from_the_same_snapshot() -> None:
    rig = BatchRig()
    rig.enable_capacity(SCOPE, rows=2, batches=1)
    stale = reservation(rig.store, SCOPE.target, 2)
    assert post_batch(rig.service()).status_code == 202
    with pytest.raises(PreconditionFailed):
        rig.store.transact((stale,))


def test_abandoned_batch_returns_its_capacity_once() -> None:
    rig = BatchRig()
    rig.enable_capacity(SCOPE, rows=2, batches=1)
    rig.interrupt(AFTER_RESERVATION)
    rig.clock.advance(ADMISSION_TIMEOUT + timedelta(milliseconds=1))
    assert reconcile_batch(rig)
    assert not reconcile_batch(rig)
    assert post_batch(rig.service(), "replacement").status_code == 202


def test_restore_rebuilds_committed_manifest_even_if_new_capacity_is_lower() -> None:
    rig = ManifestRig(manifest(LOAD, 2))
    rig.store.transact((StatePut(PROFILE),))
    rig.enable_capacity(SCOPE, rows=2, batches=1)
    snapshot = rig.store.snapshot()
    assert post_batch(rig.service(), body=rig.body).status_code == 202
    ledger = capacity_key(SCOPE.target)
    before = tuple(
        StateItem(entry.key, {**entry.attributes, ROW_LIMIT: 1}) if entry.key == ledger else entry
        for entry in snapshot
    )
    _recover(rig, before)
    capacity = rig.store.get_strong(ledger)
    assert capacity and capacity.attributes[PENDING_ROWS] == 2


@pytest.mark.parametrize(
    ("deployment", "isolated"),
    [("dev-celcer", True), ("certification", False), ("production", False)],
)
def test_restored_store_preserves_only_celcer_capacity(deployment: str, isolated: bool) -> None:
    destination = f"invoicing-{deployment}-restore-{'a' * 32}"
    store = DynamoStateStore.recovery(Mock(), destination, lambda: True)
    assert store.isolate_bulk is isolated


def test_missing_capacity_keeps_checkout_available_without_writing_a_batch() -> None:
    rig = BatchRig()
    rig.store.isolate_bulk = True
    service = rig.service()
    assert post_batch(service).status_code == 503
    assert not rig.store.snapshot() and not tuple(rig.objects.versions(""))
    assert InvoiceHandler(service, _validate_invoice).post(SCOPE, "sale", BODY).status_code == 202


def test_bulk_header_and_import_share_the_issuer_group_after_activation() -> None:
    rig = BatchRig()
    digest = sha256(SCOPE.issuer_id.encode()).hexdigest()
    rig.store.bulk_groups = BulkRecoveryGroups((None, None, digest, None))
    rig.enable_capacity(SCOPE, rows=2, batches=1)
    receipt = post_batch(rig.service())
    assert receipt.status_code == 202
    identifier = loads(receipt.body)["id"]
    header = rig.store.get_strong(batch_header_key(identifier))
    assert header
    (intent,) = import_intents(rig, identifier)
    expected = {f"DUE#{SCOPE.environment}#B{index:02d}" for index in range(2, 16, GROUP_COUNT)}
    assert all(record.attributes["dueShard"] in expected for record in (header, intent))


def test_unassigned_issuer_keeps_checkout_and_replay_but_cannot_open_another_batch() -> None:
    rig = BatchRig()
    rig.enable_capacity(SCOPE, rows=4, batches=2)
    service = rig.service()
    accepted = post_batch(service)
    assert accepted.status_code == 202
    rig.store.bulk_groups = BulkRecoveryGroups((sha256(b"another").hexdigest(), None, None, None))
    assert post_batch(service).body == accepted.body
    assert post_batch(service, "fresh", BATCH_BODY.replace("daily", "other")).status_code == 503
    assert InvoiceHandler(service, _validate_invoice).post(SCOPE, "sale", BODY).status_code == 202


def test_committed_manifest_outside_current_assignment_recovers_in_bulk() -> None:
    rig = ManifestRig(manifest(LOAD, 2))
    rig.store.transact((StatePut(PROFILE),))
    rig.enable_capacity(SCOPE, rows=2, batches=1)
    before = rig.store.snapshot()
    receipt = post_batch(rig.service(), body=rig.body)
    assert receipt.status_code == 202
    rig.store.bulk_groups = BulkRecoveryGroups((sha256(b"other").hexdigest(), None, None, None))
    _recover(rig, before)
    identifier = loads(receipt.body)["id"]
    header = rig.store.get_strong(batch_header_key(identifier))
    assert header
    (intent,) = import_intents(rig, identifier)
    assert all(
        str(record.attributes["dueShard"]).startswith(f"DUE#{SCOPE.environment}#B")
        for record in (header, intent)
    )
    assert post_batch(rig.service(), body=rig.body).status_code == 202
