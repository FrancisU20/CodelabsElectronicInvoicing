import json
from collections.abc import Callable

from invoicing.application.admission.admission_service import AdmissionService
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.feed.change_feed import ChangeFeed
from invoicing.composition.api import _invoice_fields
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.handlers.feed_handler import FeedHandler
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.invoice_handler import InvoiceHandler
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_m2m_security import SecurityRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector

FIXTURE_DOCUMENT = "fiscal-fixture"


class PublicApiRig(SecurityRig):
    def __init__(
        self,
        faults: MemoryFaultInjector | None = None,
        validate_size: Callable[[InvoiceRequest], None] | None = None,
    ) -> None:
        super().__init__()
        admission = AdmissionService(
            self.objects,
            self.store,
            self.clock,
            faults or MemoryFaultInjector(),
            observer=self.observer,
            validate_size=validate_size,
        )
        self.handler._invoice = InvoiceHandler(admission, _invoice_fields)
        self.handler._feed = FeedHandler(ChangeFeed(self.store, self.clock, bytes(range(32))))

    def call(
        self,
        route: str,
        payload: JsonValue = None,
        *,
        document: str = FIXTURE_DOCUMENT,
        key: str = "request-1",
    ) -> HttpResponse:
        method, _, template = route.partition(" ")
        path = template.replace("{issuerId}", SCOPE.issuer_id).replace("{documentId}", document)
        event = self.event(method, path)
        event["headers"] = {"Idempotency-Key": key}
        event["body"] = json.dumps(payload)
        return self.handler.handle(event)
