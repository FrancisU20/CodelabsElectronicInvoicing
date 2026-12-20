import json
from datetime import UTC, datetime

import pytest

from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_service import (
    AdmissionService,
)
from invoicing.application.admission.batch_capacity import (
    BATCH_LIMIT,
    OPEN_BATCHES,
    PENDING_ROWS,
    ROW_LIMIT,
    capacity_key,
)
from invoicing.application.admission.batch_request import BatchRequest
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_value import StateValue
from tests.acceptance.test_invoice_admission import BODY, SCOPE
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

TRANSPORT = "transport-batch"

REFERENCE = StateKey("ISSUER#issuer-test#CERTIFICATION", "BATCHREF#daily")

BATCH_BODY = json.dumps(
    {
        "documentType": "01",
        "batchExternalId": "daily",
        "rows": [json.loads(BODY), {**json.loads(BODY), "externalId": "second", "estab": "002"}],
    }
)


class BatchRig:
    def __init__(self, objects: MemoryObjectStore | None = None) -> None:
        self.clock = MemoryClock(datetime(2026, 12, 10, tzinfo=UTC))
        self.store = MemoryStateStore()
        self.objects = objects if objects is not None else MemoryObjectStore()
        self.journal = AdmissionJournal(self.objects)
        self.request = BatchRequest.from_payload(SCOPE, TRANSPORT, json.loads(BATCH_BODY), None)
        self.observer = RecordingTransitionObserver()

    def enable_capacity(self, scope: AdmissionScope, *, rows: int, batches: int) -> None:
        self.store.isolate_bulk = True
        fields: dict[str, StateValue] = {
            PENDING_ROWS: 0,
            OPEN_BATCHES: 0,
            ROW_LIMIT: rows,
            BATCH_LIMIT: batches,
        }
        self.store.transact((StatePut(StateItem(capacity_key(scope.target), fields)),))

    def service(self, *points: FaultPoint) -> AdmissionService:
        return AdmissionService(
            self.objects,
            self.store,
            self.clock,
            MemoryFaultInjector(frozenset(points)),
            observer=self.observer,
        )

    def interrupt(self, point: FaultPoint) -> str:
        with pytest.raises(InjectedFault):
            self.service(point).reserve(self.request)
        anchor = self.journal.anchor(SCOPE.target, self.request.admission_key)
        assert anchor is not None
        return anchor.document_id
