from collections import deque
from collections.abc import Callable
from itertools import takewhile

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.batch_checkpoint import BatchCheckpoint
from invoicing.application.batches.batch_source import BatchSource, RowEffects
from invoicing.application.batches.row_contention import RowContention
from invoicing.application.document_effects import IMPORT_OPERATION
from invoicing.application.due_index import epoch_ms
from invoicing.application.import_row import ImportRow
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint

CHECKPOINT_MARGIN_MS = 120_000
BEFORE_CHECKPOINT = FaultPoint("import.before_checkpoint")
AFTER_CHECKPOINT = FaultPoint("import.after_checkpoint")


class BatchImporter:
    def __init__(
        self, source: BatchSource, publisher: OutboxPublisher, clock: Clock, faults: FaultInjector
    ) -> None:
        self._source = source
        self._publisher = publisher
        self._clock = clock
        self._faults = faults

    def process(
        self,
        intent: OutboxIntent,
        target: AdmissionTarget,
        remaining_ms: Callable[[], int],
        effects: RowEffects,
    ) -> OutboxEffectOutcome:
        if intent.operation != IMPORT_OPERATION or intent.message.issuer_id != target.issuer_id:
            return OutboxEffectOutcome.IGNORED

        def prepare(current: OutboxIntent) -> OutboxEffect:
            checkpoint = self._source.open(current, target)
            if checkpoint is None or current.message != intent.message:
                raise ValueError("Inactive or mismatched batch")
            through = self._materialize(checkpoint, remaining_ms, effects)
            return self._checkpoint(checkpoint, through)

        return self._publisher.apply_effect(
            intent.key, target.environment, intent.revision, prepare, operation=IMPORT_OPERATION
        )

    def _materialize(
        self, checkpoint: BatchCheckpoint, remaining_ms: Callable[[], int], effects: RowEffects
    ) -> int:
        if remaining_ms() <= CHECKPOINT_MARGIN_MS:
            return checkpoint.position
        rows = self._source.entries(checkpoint)
        positions = range(checkpoint.position + 1, checkpoint.count + 1)
        available = takewhile(lambda position: remaining_ms() > CHECKPOINT_MARGIN_MS, positions)

        def read(position: int) -> ImportRow:
            row = next(rows, None)
            if row is None or row.position != position:
                raise ValueError("Incomplete batch")
            return row

        def write(row: ImportRow) -> int:
            self._source.materialize(row, effects)
            return row.position

        ready = takewhile(lambda row: remaining_ms() > CHECKPOINT_MARGIN_MS, map(read, available))
        progress: deque[int] = deque(maxlen=1)
        try:
            progress.extend(map(write, ready))
        except RowContention:
            if not progress:
                raise
        through = progress[0] if progress else checkpoint.position
        if through == checkpoint.count and next(rows, None) is not None:
            raise ValueError("Unexpected extra batch row")
        return through

    def _checkpoint(self, checkpoint: BatchCheckpoint, through: int) -> OutboxEffect:
        operations = (checkpoint.advance(through),) if through > checkpoint.position else ()
        retry_at = epoch_ms(self._clock.now()) if through < checkpoint.count else None
        self._faults.hit(BEFORE_CHECKPOINT)
        return OutboxEffect(operations, retry_at, lambda: self._faults.hit(AFTER_CHECKPOINT))
