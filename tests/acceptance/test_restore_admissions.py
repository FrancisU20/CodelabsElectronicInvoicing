from dataclasses import replace
from datetime import datetime, timedelta
from json import loads

import pytest

from invoicing.application.admission.admission_outcome import AdmissionOutcome
from invoicing.application.admission.admission_records import (
    admission_state_key,
    batch_header_key,
    document_header_key,
)
from invoicing.application.admission.admission_service import AFTER_RESERVATION, AdmissionService
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.admission.manifest_admission import manifest_reference
from invoicing.application.batch_counters import counts
from invoicing.application.batches.batch_importer import BatchImporter
from invoicing.application.batches.batch_materializer import BatchMaterializer
from invoicing.application.batches.batch_source import BatchSource
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.application.restore.admission_discovery import AdmissionDiscovery
from invoicing.application.restore.plan_line import PlanLine
from invoicing.application.restore.restore_admissions import RestoreAdmissions
from invoicing.application.restore.restore_orchestrator import RestoreOrchestrator
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.domain.batch_row import row_document_id
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_invoice_admission import BODY, SCOPE
from tests.acceptance.test_restore_orchestrator import APPROVAL, CONTROL, PROOF, RUN
from tests.fakes.batch_operations import import_intents
from tests.fakes.batch_rig import BATCH_BODY, TRANSPORT
from tests.fakes.manifest_rig import ManifestRig
from tests.fakes.memory_control_params import MemoryControlParams
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_queue import MemoryQueue
from tests.fakes.memory_state_store import MemoryStateStore

pytestmark = pytest.mark.arch("§4.1 §7.4 §7.5 §17 P-02(d)")
PROFILE = StateItem(
    StateKey(f"ISSUER#{SCOPE.issuer_id}", f"PROFILE#{SCOPE.environment}"),
    {
        "ruc": SCOPE.issuer_ruc,
        "businessName": "Tests",
        "headOffice": "Test",
        "providerRuc": SCOPE.issuer_ruc,
        "accountingRequired": False,
        "rimpeProfile": "NONE",
    },
)


def _cut(rig: ManifestRig, channel: str, pending: bool) -> str:
    def admit(service: AdmissionService) -> AdmissionOutcome:
        if channel == "invoice":
            return service.admit(InvoiceRequest.from_payload(SCOPE, TRANSPORT, loads(BODY)))
        body = rig.body if channel == "manifest" else BATCH_BODY
        return service.admit_batch(SCOPE, TRANSPORT, loads(body))

    rig.store.transact((StatePut(PROFILE),))
    before = rig.store.snapshot()
    with pytest.raises(InjectedFault):
        admit(rig.service(AFTER_RESERVATION))
    captured = rig.store.snapshot() if pending else before
    rig.clock.advance(timedelta(seconds=1))
    original = admit(rig.service())
    if channel == "manifest":
        reference = manifest_reference(rig.anchor())
        rig.objects.mark_deleted(reference.key)
        rig.objects.put_if_absent(reference.key, b"{}\n")
    rig.store = MemoryStateStore()
    rig.store.transact(tuple(map(StatePut, captured)))
    return original.document_id


def _recover(rig: ManifestRig, *, point: datetime | None = None) -> RestoreOrchestrator:
    run = replace(RUN, point=point or rig.clock.now() - timedelta(seconds=1))
    proof = replace(PROOF, paused_at=rig.clock.now())
    rig.clock.advance(timedelta(seconds=15))
    restore = RestoreOrchestrator(run, rig.objects, MemoryControlParams(CONTROL), rig.clock)
    restore.freeze(proof, APPROVAL)
    restore.execute(RestoreStep.TABLE, lambda: 1)
    restore.execute(RestoreStep.VALIDATE, lambda: 1, approval_digest=APPROVAL)
    discovery = AdmissionDiscovery(rig.objects, run)
    assert discovery.discover(restore) == 1
    recover = RestoreAdmissions(rig.store, rig.objects, rig.observer)

    def interrupt(target: AdmissionTarget, line: PlanLine) -> None:
        recover(target, line)
        raise InterruptedError()

    with pytest.raises(InterruptedError):
        discovery.apply(restore, interrupt)
    activated = rig.store.snapshot()
    assert discovery.apply(restore, recover) == 1
    assert rig.store.snapshot() == activated
    return restore


@pytest.mark.parametrize("channel", ["invoice", "inline", "manifest"])
@pytest.mark.parametrize("pending", [False, True], ids=["missing", "pending"])
def test_restore_activates_committed_admissions_once_without_client(
    channel: str, pending: bool
) -> None:
    rig = ManifestRig()
    identifier = _cut(rig, channel, pending)
    _recover(rig)
    request = (
        InvoiceRequest.from_payload(SCOPE, TRANSPORT, loads(BODY))
        if channel == "invoice"
        else rig.request
    )
    admission = rig.store.get_strong(admission_state_key(request.admission_key))
    assert admission and admission.attributes["state"] == "ACTIVE"
    owner = rig.store.get_strong(request.reservation_key)
    assert owner and owner.attributes["ownerAdmissionKey"] == request.admission_key
    assert owner.attributes["resourceId"] == identifier and owner.attributes["state"] == "ACTIVE"
    assert sum(record.key.sort_key.startswith("INTENT#") for record in rig.store.snapshot()) == 1
    if channel == "invoice":
        header = rig.store.get_strong(document_header_key(identifier))
        assert header and header.attributes["fiscalStatus"] == "ACCEPTED"
        return
    _import(rig, identifier)


def _import(rig: ManifestRig, identifier: str) -> None:
    (stored,) = import_intents(rig, identifier)
    intent = OutboxIntent.read(stored, SCOPE.environment)
    assert intent
    publisher = OutboxPublisher(
        rig.store,
        MemoryQueue(),
        rig.clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=rig.observer,
        import_queue=MemoryQueue(),
        bulk_queue=MemoryQueue(),
    )
    assert publisher.publish_pending(intent.key, SCOPE.environment)
    effects = BatchMaterializer(rig.service(), SCOPE).effects
    worker = BatchImporter(
        BatchSource(rig.store, rig.objects), publisher, rig.clock, MemoryFaultInjector()
    )
    worker.process(intent, SCOPE.target, lambda: 180_000, effects)
    header = rig.store.get_strong(batch_header_key(identifier))
    assert header and header.attributes["importedThrough"] == 2
    assert counts(rig.store, identifier) == {"ACCEPTED": 2}
    assert all(
        rig.store.get_strong(document_header_key(row_document_id(identifier, position)))
        for position in (1, 2)
    )


@pytest.mark.parametrize("field", ["ownerAdmissionKey", "resourceId", "payloadHash"])
def test_restore_rechecks_active_reservation_before_advancing_cursor(field: str) -> None:
    rig = ManifestRig()
    rig.service().admit(rig.request)
    reservation = rig.store.get_strong(rig.request.reservation_key)
    assert reservation
    reservation.attributes[field] = "different"
    rig.store.transact((StatePut(reservation),))
    snapshot = rig.store.snapshot()
    with pytest.raises(ValueError, match="Incompatible restored reservation"):
        _recover(rig)
    assert rig.store.snapshot() == snapshot
    assert rig.objects.get(f"{RUN.prefix}{SCOPE.issuer_id}/cursor.json") is None


@pytest.mark.parametrize("channel", ["invoice", "inline"])
def test_restore_rejects_custody_different_from_the_committed_anchor(channel: str) -> None:
    rig = ManifestRig()
    identifier = _cut(rig, channel, True)
    key = document_header_key(identifier) if channel == "invoice" else batch_header_key(identifier)
    header = rig.store.get_strong(key)
    assert header is not None
    changed = {**header.attributes, "signingCustody": "CLIENT_MANAGED", "custodyVersion": 4}
    rig.store.transact((StatePut(StateItem(key, changed)),))
    with pytest.raises(ValueError, match="Inconsistent restored custody"):
        _recover(rig)
    assert rig.store.get_strong(key) == StateItem(key, changed)
