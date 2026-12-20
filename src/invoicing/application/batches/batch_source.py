from collections.abc import Callable, Iterator
from itertools import islice, repeat, starmap

from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.batch_capacity import adjust
from invoicing.application.admission.batch_content import batch_entries
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.manifest_admission import (
    manifest_destination,
)
from invoicing.application.batch_checkpoint import BatchCheckpoint
from invoicing.application.batch_counters import ROW_STATE, TERMINAL_STATES
from invoicing.application.batches.row_contention import RowContention
from invoicing.application.document_effects import ABSENT, IMPORT_OPERATION
from invoicing.application.fiscal_generation import generation_can_process
from invoicing.application.import_row import ImportRow
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.state.state_value import StateValue
from invoicing.ports.write_conflict import WriteConflict

ROW_WRITE_ATTEMPTS = 3

type RowEffects = Callable[[ImportRow], tuple[dict[str, StateValue], tuple[StateOperation, ...]]]


class BatchSource:
    def __init__(self, store: StateStore, objects: ObjectStore) -> None:
        self._store = store
        self._objects = objects
        self._journal = AdmissionJournal(objects)

    def open(self, intent: OutboxIntent, target: AdmissionTarget) -> BatchCheckpoint | None:
        batch_id = intent.message.resource_id
        if intent.operation != IMPORT_OPERATION or intent.message.issuer_id != target.issuer_id:
            return None
        header = self._store.get_strong(batch_header_key(batch_id))
        if header is None:
            return None
        fields = header.attributes
        if (
            fields.get("fiscalStatus") != FiscalStatus.ACCEPTED
            or fields.get("issuerId") != target.issuer_id
            or fields.get("fiscalEnvironment") != target.environment
            or fields.get("revision") != intent.revision
            or not generation_can_process(self._store, target, header)
        ):
            return None
        return self._checkpoint(target, batch_id, header)

    def _checkpoint(
        self, target: AdmissionTarget, batch_id: str, header: StateItem
    ) -> BatchCheckpoint | None:
        fields = header.attributes
        owner = fields.get("admissionKey")
        position = fields.get("importedThrough")
        count = fields.get("rowCount")
        if not isinstance(owner, str) or type(position) is not int or type(count) is not int:
            raise ValueError("Invalid batch header")
        decision = self._journal.decision(target, owner)
        if (
            not decision
            or decision.outcome != DecisionOutcome.COMMITTED
            or decision.document_id != batch_id
        ):
            return None
        if not 0 <= position < count:
            raise ValueError("Invalid batch checkpoint")
        return BatchCheckpoint(batch_id, target, owner, position, count)

    def materialize(self, row: ImportRow, effects: RowEffects) -> None:
        if not any(starmap(self._write, repeat((row, effects), ROW_WRITE_ATTEMPTS))):
            raise RowContention()

    def _write(self, row: ImportRow, effects: RowEffects) -> bool:
        existing = self._store.get_strong(row.key)
        if existing is not None:
            if existing.attributes.get("documentId") != row.document_id:
                raise ValueError("Batch row belongs to another document")
            return True
        try:
            attributes, operations = effects(row)
            if self._store.isolate_bulk and str(attributes.get(ROW_STATE)) in TERMINAL_STATES:
                operations += (adjust(row.checkpoint.target, rows=-1),)
            stored = StateItem(row.key, {**attributes, "documentId": row.document_id})
            self._store.transact((StatePut(stored, (ABSENT,)), *operations))
        except (PreconditionFailed, WriteConflict):
            return False
        return True

    def entries(self, checkpoint: BatchCheckpoint) -> Iterator[ImportRow]:
        payload = self._journal.payload(
            checkpoint.target, checkpoint.admission_key, checkpoint.batch_id
        )
        rows = payload.get("rows")
        if isinstance(rows, list) and len(rows) != checkpoint.count:
            raise ValueError("Invalid inline batch")
        destination = manifest_destination(checkpoint.target, checkpoint.batch_id)
        source = batch_entries(self._objects, payload, destination)
        remaining = islice(source, checkpoint.position, None)
        return (
            ImportRow(checkpoint, position, row, span)
            for position, (row, span) in enumerate(remaining, checkpoint.position + 1)
        )
