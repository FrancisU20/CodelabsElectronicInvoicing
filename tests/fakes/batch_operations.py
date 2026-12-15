from invoicing.application.admission.admission_reconciler import AdmissionReconciler
from invoicing.application.admission.admission_records import admission_state_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_service import (
    AdmissionService,
)
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_range import StateRange
from tests.acceptance.test_invoice_admission import (
    SCOPE,
    _validate_invoice,
)
from tests.fakes.batch_rig import BATCH_BODY, TRANSPORT, BatchRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector


def post_batch(
    service: AdmissionService,
    transport: str = TRANSPORT,
    body: str = BATCH_BODY,
    *,
    scope: AdmissionScope = SCOPE,
) -> HttpResponse:
    return InvoiceHandler(service, _validate_invoice).post_batch(scope, transport, body)


def reconcile_batch(rig: BatchRig) -> bool:
    reconciler = AdmissionReconciler(
        rig.store, rig.objects, rig.clock, MemoryFaultInjector(), observer=rig.observer
    )
    return reconciler.reconcile(admission_state_key(rig.request.admission_key), SCOPE.environment)


def import_intents(rig: BatchRig, identifier: str) -> tuple[StateItem, ...]:
    return rig.store.query_strong(
        StateRange(f"BATCH#{identifier}", "INTENT#", "INTENT#~"), limit=2
    ).items
