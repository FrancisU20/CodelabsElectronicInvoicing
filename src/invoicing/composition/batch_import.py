from collections.abc import Callable
from datetime import timedelta
from functools import cache
from typing import cast

from aws_lambda_powertools.utilities.typing import LambdaContext

from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.adapters.sqs.fair_queue import FairQueue
from invoicing.adapters.sqs.sqs_client import SqsClient
from invoicing.adapters.sqs.sqs_message_visibility import SqsMessageVisibility
from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_service import AdmissionService
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.invoice_size_guard import InvoiceSizeGuard
from invoicing.application.batch_checkpoint import BatchCheckpoint
from invoicing.application.batches.batch_importer import BatchImporter
from invoicing.application.batches.batch_materializer import BatchMaterializer
from invoicing.application.batches.batch_source import BatchSource, RowEffects
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.application.signing.issuer_profile import load_issuer_profile, read_invoice_issuer
from invoicing.composition.import_halt import ImportHalt, restart_run
from invoicing.composition.intent_batch import consume
from invoicing.composition.intent_route import IntentRoute
from invoicing.composition.measured_manifest import MeasuredManifest
from invoicing.composition.outbox import CLAIM_SECONDS, PUBLICATION_SECONDS
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


def import_route(
    worker: BatchImporter,
    environment: FiscalEnvironment,
    remaining_ms: Callable[[], int],
    effects: RowEffects,
) -> IntentRoute:
    def process(intent: OutboxIntent) -> OutboxEffectOutcome:
        target = AdmissionTarget(intent.message.issuer_id, environment)
        return worker.process(intent, target, remaining_ms, effects)

    return IntentRoute(process, batch=True)


@cache
def _importer() -> tuple[
    Runtime, BatchImporter, AdmissionService, SqsMessageVisibility, ImportHalt | None
]:
    runtime = Runtime()
    client = cast(SqsClient, runtime.session.client("sqs"))
    queue = FairQueue(client, runtime.settings["IMPORT_QUEUE"])
    publisher = OutboxPublisher(
        runtime.store,
        queue,
        runtime.clock,
        OutboxTiming(timedelta(seconds=CLAIM_SECONDS), timedelta(seconds=PUBLICATION_SECONDS)),
        observer=runtime.observer,
        import_queue=queue,
    )
    run = restart_run(runtime.settings, runtime.environment)
    objects = runtime.objects(MeasuredManifest) if run else runtime.objects()
    halt = ImportHalt(runtime.store, objects, run) if run else None
    source = halt or BatchSource(runtime.store, objects)
    service = AdmissionService(
        objects,
        runtime.store,
        runtime.clock,
        runtime.faults,
        observer=runtime.observer,
        validate_size=InvoiceSizeGuard(runtime.store, SriInvoiceXml()).validate,
    )
    return (
        runtime,
        BatchImporter(source, publisher, runtime.clock, halt or runtime.faults),
        service,
        SqsMessageVisibility(client),
        halt,
    )


def handler(event: JsonValue, context: LambdaContext) -> dict[str, JsonValue]:
    runtime, worker, service, visibility, halt = _importer()

    @cache
    def materializer(checkpoint: BatchCheckpoint) -> BatchMaterializer:
        header = runtime.store.get_strong(batch_header_key(checkpoint.batch_id))
        target = checkpoint.target
        issuer = read_invoice_issuer(load_issuer_profile(runtime.store, target))
        match header.attributes if header else {}:
            case {"clientId": str(client), "activationGeneration": int(generation)} as fields:
                scope = AdmissionScope(
                    target.issuer_id,
                    client,
                    target.environment,
                    generation,
                    issuer.ruc,
                    CustodyPolicy.read(fields),
                )
                return BatchMaterializer(service, scope)
        raise ValueError("Missing batch scope")

    route = import_route(
        worker,
        runtime.environment,
        (lambda: halt.remaining(context.get_remaining_time_in_millis))
        if halt
        else context.get_remaining_time_in_millis,
        lambda row: materializer(row.checkpoint).effects(row),
    )
    return consume(runtime, event, route, visibility=visibility)
