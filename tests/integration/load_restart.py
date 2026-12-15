from collections.abc import Callable, Iterator
from json import dumps
from os import environ
from unittest.mock import patch

from aws_lambda_powertools.utilities.typing import LambdaContext

from invoicing.adapters.s3.s3_object_store import S3ObjectStore
from invoicing.application.admission.batch_envelope import MANIFEST_MAX_ROWS
from invoicing.application.batches.batch_importer import (
    AFTER_CHECKPOINT,
    CHECKPOINT_MARGIN_MS,
    BatchImporter,
)
from invoicing.application.batches.batch_source import RowEffects
from invoicing.application.batches.import_row import ImportRow
from invoicing.composition import batch_import
from invoicing.composition.intent_route import IntentRoute
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_store import StateOperation
from invoicing.ports.state.state_value import StateValue


class HalfwayStop:
    def __init__(self, run: str, size: int) -> None:
        self.run = run
        self.size = size
        self.stopped = False

    def track(self, effects: RowEffects) -> RowEffects:
        def apply(row: ImportRow) -> tuple[dict[str, StateValue], tuple[StateOperation, ...]]:
            if (
                row.checkpoint.count != self.size
                or row.payload.get("externalId") != f"{self.run}-{row.position - 1}"
            ):
                raise ValueError("Unexpected load row")
            prepared = effects(row)
            self.stopped = row.position == self.size // 2
            return prepared

        return apply

    def remaining(self, real: Callable[[], int]) -> int:
        return CHECKPOINT_MARGIN_MS if self.stopped else real()

    def hit(self, point: FaultPoint) -> None:
        if self.stopped and point == AFTER_CHECKPOINT:
            print(dumps({"checkpointCut": self.size // 2}))
            raise InjectedFault(point)


def _read_offsets() -> Callable[..., Iterator[str]]:
    lines = S3ObjectStore.lines

    def measured(
        store: S3ObjectStore, reference: ObjectRef, *, span: range | None = None
    ) -> Iterator[str]:
        print(dumps({"manifestOffset": span.start if span else 0}))
        yield from lines(store, reference, span=span)

    return measured


def handler(event: JsonValue, context: LambdaContext) -> dict[str, JsonValue]:
    if (
        environ["DEPLOYMENT_ENVIRONMENT"] != "dev"
        or environ["FISCAL_ENVIRONMENT"] != FiscalEnvironment.CERTIFICATION
    ):
        raise ValueError("Isolated certification runner required")
    stop = HalfwayStop(environ["INVOICING_DEV_BATCH_RUN"], MANIFEST_MAX_ROWS)
    _, worker, _, _ = batch_import._importer()
    route = batch_import.import_route

    def controlled(
        importer: BatchImporter,
        environment: FiscalEnvironment,
        remaining: Callable[[], int],
        effects: RowEffects,
    ) -> IntentRoute:
        return route(importer, environment, lambda: stop.remaining(remaining), stop.track(effects))

    with (
        patch.object(S3ObjectStore, "lines", _read_offsets()),
        patch.object(worker, "_faults", stop),
        patch.object(batch_import, "import_route", controlled),
    ):
        outcome = batch_import.handler(event, context)
    if stop.stopped:
        batch_import._importer.cache_clear()
    return outcome
