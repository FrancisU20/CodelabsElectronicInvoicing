from dataclasses import dataclass

from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.batches.batch_checkpoint import BatchCheckpoint
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class ImportRow:
    checkpoint: BatchCheckpoint
    position: int
    payload: dict[str, JsonValue]
    span: range | None = None

    @property
    def key(self) -> StateKey:
        partition = batch_header_key(self.checkpoint.batch_id).partition_key
        return StateKey(partition, f"ITEM#{self.position:05d}")

    @property
    def document_id(self) -> str:
        return row_document_id(self.checkpoint.batch_id, self.position)
