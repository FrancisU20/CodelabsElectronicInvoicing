from collections.abc import Callable

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.batches.batch_importer import BatchImporter
from invoicing.application.batches.batch_source import RowEffects
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.composition.intent_route import IntentRoute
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
