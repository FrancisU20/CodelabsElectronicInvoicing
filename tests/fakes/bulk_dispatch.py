import json
from datetime import timedelta

from invoicing.application.admission.manifest_admission import manifest_reference
from invoicing.application.batches.batch_importer import BatchImporter
from invoicing.application.batches.batch_materializer import BatchMaterializer
from invoicing.application.batches.batch_source import BatchSource
from invoicing.application.dispatch.soap_limiter import BULK_CALLS
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_key import StateKey
from tests.acceptance.test_delivery_safety import RECIPIENT
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_sign_invoice import PAYLOAD, SigningTestRig
from tests.fakes.batch_operations import import_intents, post_batch
from tests.fakes.batch_rig import TRANSPORT
from tests.fakes.manifest_rig import ManifestRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_queue import MemoryQueue

FIRST = json.dumps({**PAYLOAD, "estab": "002", "externalId": "origin-ñ"}, ensure_ascii=False)

LAST = json.dumps({**PAYLOAD, "deliveryEmail": RECIPIENT})


def held_batch(manifest: bool) -> tuple[ManifestRig, OutboxIntent]:
    batch = ManifestRig(f"{FIRST}\r\n{LAST}".encode())
    inline = {
        "batchExternalId": "daily",
        "documentType": "01",
        "rows": [json.loads(FIRST), json.loads(LAST)],
    }
    accepted = post_batch(
        batch.service(), TRANSPORT, batch.body if manifest else json.dumps(inline)
    )
    assert accepted.status_code == 202
    identifier = json.loads(accepted.body)["id"]
    if manifest:
        reference = manifest_reference(batch.anchor())
        batch.objects.mark_deleted(reference.key)
        batch.objects.put_if_absent(reference.key, b"{}\n")
    (stored,) = import_intents(batch, identifier)
    intent = OutboxIntent.read(stored, SCOPE.environment)
    assert intent is not None
    return batch, intent


def import_batch(
    batch: ManifestRig,
    intent: OutboxIntent,
    rig: SigningTestRig,
    faults: MemoryFaultInjector | None = None,
) -> MemoryQueue:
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
        faults or MemoryFaultInjector(),
    )
    effects = BatchMaterializer(batch.service(), SCOPE).effects
    assert series.outbox.publish_pending(intent.key, SCOPE.environment)
    assert (
        importer.process(intent, SCOPE.target, lambda: 180_000, effects)
        == OutboxEffectOutcome.APPLIED
    )
    return bulk


def advance_bulk(rig: SigningTestRig, identifier: str) -> None:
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


def assert_bulk_window(rig: SigningTestRig, operation: str) -> None:
    second = int(rig.series.clock.now().timestamp())
    shard = StateKey(f"SOAP_LIMIT#{SCOPE.environment}#{operation}", f"SHARD#0#{second}")
    assert rig.series.attributes(shard)[BULK_CALLS] == 1
