from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.series.series_turns import SeriesTurns
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_key import StateKey


class SeriesTurnWorker:
    def __init__(self, turns: SeriesTurns, outbox: OutboxPublisher) -> None:
        self._turns = turns
        self._outbox = outbox

    def process(
        self, key: StateKey, environment: FiscalEnvironment, revision: int
    ) -> OutboxEffectOutcome:
        return self._outbox.apply_effect(
            key,
            environment,
            revision,
            lambda intent: self._turns.prepare(
                DocumentProgress(
                    AdmissionTarget(intent.message.issuer_id, environment),
                    intent.message.resource_id,
                    intent.revision,
                )
            ),
        )
