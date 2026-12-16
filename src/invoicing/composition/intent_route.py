from collections.abc import Callable
from dataclasses import dataclass

from invoicing.application.admission.admission_records import batch_header_key, document_header_key
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import INTENT_PREFIX, OutboxIntent
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class IntentRoute:
    process: Callable[[OutboxIntent], OutboxEffectOutcome]
    batch: bool = False

    def key(self, resource: str, intent_id: str) -> StateKey:
        header = batch_header_key if self.batch else document_header_key
        return StateKey(header(resource).partition_key, f"{INTENT_PREFIX}{intent_id}")
