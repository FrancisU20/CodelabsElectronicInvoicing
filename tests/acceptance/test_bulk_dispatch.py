import json
from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock

import pytest

from invoicing.application.admission.admission_records import batch_header_key, document_header_key
from invoicing.application.admission.close_rejected_case import CloseRejectedCase
from invoicing.application.admission.manifest_admission import manifest_reference
from invoicing.application.authorization.authorization_settings import AUTHORIZE_OPERATION
from invoicing.application.batches.batch_counters import CLOSED, ROW_STATE, counts
from invoicing.application.batches.batch_importer import BatchImporter
from invoicing.application.batches.batch_lifecycle import BatchLifecycle
from invoicing.application.batches.batch_materializer import BatchMaterializer
from invoicing.application.batches.batch_queries import BatchQueries
from invoicing.application.batches.batch_source import BatchSource
from invoicing.application.dispatch.dispatch_settings import RECEIVE_OPERATION
from invoicing.application.dispatch.soap_limiter import BULK_CALLS
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import epoch_ms
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.dispatch.correction_class import CorrectionClass
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_batch_activation import _imports, _post
from tests.acceptance.test_batch_reservation import TRANSPORT
from tests.acceptance.test_credit_note import _delivery_source
from tests.acceptance.test_delivery_safety import RECIPIENT
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_invoice_correction import (
    _authorize_received,
    _correct,
    _process_revision,
    _revision_xml,
)
from tests.acceptance.test_series_turn import CUT, SERIES
from tests.acceptance.test_sign_invoice import PAYLOAD, SigningTestRig, _generate_identity
from tests.acceptance.test_soap_dispatch import _receiver
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_queue import MemoryQueue
from tests.integration.acceptance_stores import AcceptanceStores
from tests.unit.test_manifest_admission import ManifestRig

FIRST = json.dumps({**PAYLOAD, "estab": "002", "externalId": "origin-ñ"}, ensure_ascii=False)
LAST = json.dumps({**PAYLOAD, "deliveryEmail": RECIPIENT})


def _held_batch(manifest: bool) -> tuple[ManifestRig, OutboxIntent]:
    batch = ManifestRig(f"{FIRST}\r\n{LAST}".encode())
    inline = {
        "batchExternalId": "daily",
        "documentType": "01",
        "rows": [json.loads(FIRST), json.loads(LAST)],
    }
    accepted = _post(batch.service(), TRANSPORT, batch.body if manifest else json.dumps(inline))
    assert accepted.status_code == 202
    identifier = json.loads(accepted.body)["id"]
    if manifest:
        reference = manifest_reference(batch.anchor())
        batch.objects.mark_deleted(reference.key)
        batch.objects.put_if_absent(reference.key, b"{}\n")
    (stored,) = _imports(batch, identifier)
    intent = OutboxIntent.read(stored, SCOPE.environment)
    assert intent is not None
    return batch, intent


def _promote(rig: SigningTestRig) -> None:
    promoted = SCOPE.activation_generation + 1
    rig.patch_profile(StateChanges(assign={"activationGeneration": promoted}))
    key = StateKey(f"ISSUER#{SCOPE.issuer_id}", f"PROFILE#{FiscalEnvironment.PRODUCTION}")
    rig.series.state.transact((StatePut(StateItem(key, {"activationGeneration": promoted})),))


def _import(batch: ManifestRig, intent: OutboxIntent, rig: SigningTestRig) -> MemoryQueue:
    bulk = MemoryQueue()
    series = rig.series
    series.outbox = OutboxPublisher(
        series.state,
        series.queue,
        series.clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=series.observer,
        import_queue=MemoryQueue(),
        bulk_queue=bulk,
        authorization_queue=MemoryQueue(),
    )
    importer = BatchImporter(
        BatchSource(series.state, series.objects),
        series.outbox,
        series.clock,
        MemoryFaultInjector(),
    )
    effects = BatchMaterializer(batch.service(), SCOPE).effects
    assert series.outbox.publish_pending(intent.key, SCOPE.environment)
    assert (
        importer.process(intent, SCOPE.target, lambda: 180_000, effects)
        == OutboxEffectOutcome.APPLIED
    )
    return bulk


def _advance(rig: SigningTestRig, identifier: str) -> None:
    series = rig.series
    (pending,) = tuple(
        key
        for key in series.intents(identifier)
        if series.attributes(key)["state"] == IntentStatus.PENDING
        and series.attributes(key)["operation"] == INVOICE_OPERATION
    )
    assert series.outbox.publish_pending(pending, SCOPE.environment)
    assert (
        series.worker.process(pending, FiscalEnvironment.PRODUCTION, 1, lane=DispatchLane.BULK)
        == OutboxEffectOutcome.IGNORED
    )
    assert (
        series.worker.process(pending, SCOPE.environment, 1, lane=DispatchLane.BULK)
        == OutboxEffectOutcome.APPLIED
    )


def _assert_bulk_window(rig: SigningTestRig, operation: str) -> None:
    second = int(rig.series.clock.now().timestamp())
    shard = StateKey(f"SOAP_LIMIT#{SCOPE.environment}#{operation}", f"SHARD#0#{second}")
    assert rig.series.attributes(shard)[BULK_CALLS] == 1


def _assert_certification(
    rig: SigningTestRig, receiver: Mock, document: str, bulk: MemoryQueue
) -> None:
    fields = rig.series.attributes(document_header_key(document))
    assert fields["fiscalStatus"] == FiscalStatus.AUTHORIZED
    assert fields["activationGeneration"] == SCOPE.activation_generation
    assert fields["fiscalEnvironment"] == SCOPE.environment
    assert rig.signer_spy.sign.call_count == 1
    assert rig.signer_spy.sign.call_args.args[0].environment == SCOPE.environment
    assert receiver.receive.call_count == 1
    assert receiver.receive.call_args.args[0] == SCOPE.environment
    assert not rig.series.queue.messages()
    assert [message.resource_id for message in bulk.messages()] == [document] * 3


@pytest.mark.arch("§1.1 §4.1 §7.1 §7.2 §8 §17 P-06")
@pytest.mark.parametrize("manifest", [False, True], ids=["inline", "manifest"])
def test_held_batch_imports_into_bulk_after_promotion_without_changing_environment(
    manifest: bool,
) -> None:
    batch, intent = _held_batch(manifest)
    rig = SigningTestRig(_generate_identity(), AcceptanceStores(batch.store, batch.objects))
    _promote(rig)
    bulk = _import(batch, intent, rig)
    receiver = _receiver(rig, SriReception(ReceptionStatus.RECEIVED))
    document = row_document_id(intent.message.resource_id, 2)
    tuple(map(lambda stage: _advance(rig, document), range(3)))
    _assert_bulk_window(rig, RECEIVE_OPERATION)
    _authorize_received(rig, document, 1)
    _assert_bulk_window(rig, AUTHORIZE_OPERATION)
    _assert_certification(rig, receiver, document, bulk)
    notice = _delivery_source(rig).load(
        DocumentProgress(SCOPE.target, document, 1), "initial-rev1", "fixture", authorized=True
    )
    assert notice is not None and notice.recipient == RECIPIENT and len(notice.attachments) == 2
    assert len(batch.objects.list_prefix("admissions/", limit=10).objects) == 2


@pytest.mark.arch("§4.1 §7.2 §7.3")
def test_returned_bulk_row_uses_its_correction_anchor_and_keeps_the_lane() -> None:
    batch, intent = _held_batch(True)
    rig = SigningTestRig(_generate_identity(), AcceptanceStores(batch.store, batch.objects))
    bulk = _import(batch, intent, rig)
    _receiver(rig, SriReception(ReceptionStatus.RETURNED, ("35",)))
    document = row_document_id(intent.message.resource_id, 2)
    tuple(map(lambda stage: _advance(rig, document), range(3)))
    original = rig.access_key(document)
    rig.patch_profile(StateChanges(assign={"correctionEnabled": True}))
    correction = _correct(rig, document, "bulk-correction", {"placa": "ROW2026"})
    assert correction.status_code == 202
    rig.series.clock.advance(timedelta(seconds=1))
    _receiver(rig, SriReception(ReceptionStatus.RECEIVED))
    _process_revision(rig, document)
    _assert_bulk_window(rig, RECEIVE_OPERATION)
    _authorize_received(rig, document, 2)
    assert rig.access_key(document) == original
    assert b"ROW2026" in _revision_xml(rig, original)
    assert len(bulk.messages()) == 6
    assert not rig.series.queue.messages()


@pytest.mark.arch("§7.1 §7.2 §8")
def test_delayed_bulk_row_is_republished_to_bulk_without_using_interactive() -> None:
    batch, intent = _held_batch(False)
    rig = SigningTestRig(_generate_identity(), AcceptanceStores(batch.store, batch.objects))
    bulk = _import(batch, intent, rig)
    document = row_document_id(intent.message.resource_id, 2)
    (initial,) = rig.series.intents(document)
    outbox = rig.series.outbox
    assert outbox.publish_pending(initial, SCOPE.environment)
    due = epoch_ms(rig.series.clock.now() + timedelta(seconds=2))
    outcome = outbox.apply_effect(
        initial, SCOPE.environment, 1, lambda current: OutboxEffect(retry_at=due)
    )
    assert outcome == OutboxEffectOutcome.RETRY
    assert bulk.delays() == (0, 2)
    assert bulk.messages()[0] == bulk.messages()[1]
    assert not rig.series.queue.messages()


@pytest.mark.arch("§4.1 §7.1 §7.5")
def test_closed_returned_row_counts_as_terminal_and_closes_the_batch() -> None:
    batch, intent = _held_batch(False)
    rig = SigningTestRig(_generate_identity(), AcceptanceStores(batch.store, batch.objects))
    rig.series.initializer.execute(replace(SERIES, establishment="002"), CUT)
    _import(batch, intent, rig)
    identifier = intent.message.resource_id
    authorized = row_document_id(identifier, 2)
    returned = row_document_id(identifier, 1)
    _receiver(rig, SriReception(ReceptionStatus.RECEIVED))
    tuple(map(lambda stage: _advance(rig, authorized), range(3)))
    _authorize_received(rig, authorized, 1)
    rig.series.clock.advance(timedelta(seconds=1))
    _receiver(rig, SriReception(ReceptionStatus.RETURNED, ("35",)))
    tuple(map(lambda stage: _advance(rig, returned), range(3)))
    before = counts(batch.store, identifier)
    assert before["AUTHORIZED"] == before["RETURNED"] == 1 and not before.get(CLOSED)
    close = CloseRejectedCase(batch.store, rig.series.clock)
    assert close.execute(
        SCOPE.target, returned, CorrectionClass.CORRECTABLE, "case-35", operator="synthetic"
    )
    header = batch_header_key(identifier)
    row = StateKey(header.partition_key, "ITEM#00001")
    assert rig.series.attributes(row)[ROW_STATE] == CLOSED
    after = counts(batch.store, identifier)
    assert after["RETURNED"] == 0 and after[CLOSED] == 1
    batch.clock.advance(timedelta(minutes=5))
    assert BatchLifecycle(batch.store, batch.objects, batch.clock).reconcile(
        header, SCOPE.environment
    )
    assert "closedAt" in rig.series.attributes(header)
    queries = BatchQueries(batch.service(), batch.store, b"q" * 32)
    assert queries.read(SCOPE, identifier, None)["countsAreFinal"] is True
