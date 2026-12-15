import json
from datetime import timedelta

from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.batches.batch_importer import BatchImporter
from invoicing.application.batches.batch_source import BatchSource
from invoicing.application.batches.import_row import ImportRow
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.state.state_store import StateOperation
from invoicing.ports.state.state_value import StateValue
from tests.acceptance.test_batch_activation import _imports, _post
from tests.acceptance.test_batch_reservation import BatchRig
from tests.acceptance.test_invoice_admission import SCOPE
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_queue import MemoryQueue


class ImportRig(BatchRig):
    def __init__(self, *points: FaultPoint, scope: AdmissionScope = SCOPE) -> None:
        super().__init__()
        self.scope = scope
        self.batch_id = json.loads(_post(self.service(), scope=scope).body)["id"]
        self.queue = MemoryQueue()
        self.dispatch = MemoryQueue()
        self.publisher = OutboxPublisher(
            self.store,
            self.dispatch,
            self.clock,
            OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
            observer=self.observer,
            import_queue=self.queue,
        )
        self.worker = BatchImporter(
            BatchSource(self.store, self.objects),
            self.publisher,
            self.clock,
            MemoryFaultInjector(frozenset(points)),
        )
        self.positions: list[int] = []

    def intent(self) -> OutboxIntent:
        (stored,) = _imports(self, self.batch_id)
        intent = OutboxIntent.read(stored, self.scope.environment)
        assert intent is not None
        return intent

    def position(self) -> StateValue:
        header = self.store.get_strong(batch_header_key(self.batch_id))
        assert header is not None
        return header.attributes["importedThrough"]

    def effects(self, row: ImportRow) -> tuple[dict[str, StateValue], tuple[StateOperation, ...]]:
        self.positions.append(row.position)
        return {}, ()
