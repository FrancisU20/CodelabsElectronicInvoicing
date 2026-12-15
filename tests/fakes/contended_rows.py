from collections.abc import Callable

from invoicing.application.batches.batch_materializer import BatchMaterializer
from invoicing.application.batches.batch_source import RowEffects
from invoicing.application.document_effects import append_feed
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.import_row import ImportRow
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_store import StateOperation
from invoicing.ports.state.state_value import StateValue
from tests.acceptance.test_invoice_admission import SCOPE
from tests.fakes.batch_rig import BatchRig
from tests.fakes.import_rig import ImportRig


def advance_feed(rig: BatchRig) -> None:
    document = DocumentProgress(SCOPE.target, "concurrent-document", 1)
    rig.store.transact(append_feed(rig.store, document, FiscalStatus.ACCEPTED, rig.clock.now()))


def contended_rows(
    rig: BatchRig, position: int, attempts: int, interfere: Callable[[], None]
) -> RowEffects:
    scope = rig.scope if isinstance(rig, ImportRig) else SCOPE
    materializer = BatchMaterializer(rig.service(), scope)
    remaining = iter(range(attempts))

    def effects(row: ImportRow) -> tuple[dict[str, StateValue], tuple[StateOperation, ...]]:
        prepared = materializer.effects(row)
        if isinstance(rig, ImportRig):
            rig.positions.append(row.position)
        if row.position == position and next(remaining, None) is not None:
            interfere()
        return prepared

    return effects
