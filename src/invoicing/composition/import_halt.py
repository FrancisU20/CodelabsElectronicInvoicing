from collections.abc import Callable, Mapping
from hashlib import sha256
from re import fullmatch

from aws_lambda_powertools import Logger

from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.batch_envelope import MANIFEST_MAX_ROWS
from invoicing.application.batches.batch_checkpoint import BatchCheckpoint
from invoicing.application.batches.batch_importer import AFTER_CHECKPOINT, CHECKPOINT_MARGIN_MS
from invoicing.application.batches.batch_source import BatchSource, RowEffects
from invoicing.application.batches.import_row import ImportRow
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.composition.measured_manifest import MeasuredManifest
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_store import StateStore

HALT_SETTING = "INVOICING_IMPORT_HALT_AT_ROW"
HALT_POSITION = MANIFEST_MAX_ROWS // 2
LOGGER = Logger(service="invoicing")


def restart_run(settings: Mapping[str, str], environment: FiscalEnvironment) -> str | None:
    if (
        settings.get("DEPLOYMENT_ENVIRONMENT") != "dev"
        or environment != FiscalEnvironment.CERTIFICATION
    ):
        return None
    value = settings.get(HALT_SETTING)
    if not value:
        return None
    if not fullmatch(f"[a-f0-9]{{16}}:{HALT_POSITION}", value):
        raise ValueError("Invalid import test setting")
    return value.partition(":")[0]


class ImportHalt(BatchSource):
    def __init__(
        self, store: StateStore, objects: ObjectStore, run: str, position: int = HALT_POSITION
    ) -> None:
        super().__init__(store, objects)
        self.run = run
        self.position = position
        self._state = store
        self._measured = objects if isinstance(objects, MeasuredManifest) else None
        self._selected = False
        self._stopped = False
        self._fingerprint = sha256(run.encode()).hexdigest()[:12]

    def open(self, intent: OutboxIntent, target: AdmissionTarget) -> BatchCheckpoint | None:
        self._selected = False
        self._stopped = False
        checkpoint = super().open(intent, target)
        if checkpoint and checkpoint.count == 2 * self.position:
            header = self._state.get_strong(batch_header_key(checkpoint.batch_id))
            self._selected = bool(header and header.attributes.get("batchExternalId") == self.run)
        return checkpoint

    def materialize(self, row: ImportRow, effects: RowEffects) -> None:
        super().materialize(row, effects)
        if (
            not self._selected
            or row.span is None
            or row.payload.get("externalId") != f"{self.run}-{row.position - 1}"
        ):
            return
        if row.position == row.checkpoint.position + 1 and self._measured:
            LOGGER.info(
                "manifest_read",
                extra={
                    "runHash": self._fingerprint,
                    "manifestOffset": self._measured.offset,
                    "resumedAt": row.checkpoint.position,
                },
            )
        self._stopped = row.position == self.position

    def remaining(self, real: Callable[[], int]) -> int:
        return CHECKPOINT_MARGIN_MS if self._stopped else real()

    def hit(self, point: FaultPoint) -> None:
        if self._stopped and point == AFTER_CHECKPOINT:
            LOGGER.info(
                "checkpoint_cut",
                extra={"runHash": self._fingerprint, "checkpointCut": self.position},
            )
            raise InjectedFault(point)
