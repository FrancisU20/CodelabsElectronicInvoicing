from dataclasses import replace

from invoicing.application.admission.admission_error import DOCUMENT_TOO_LARGE, AdmissionError
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.admission.invoice_size_limits import UNSIGNED_XML_BYTES
from invoicing.application.series.series_identity import MAX_SEQUENTIAL
from invoicing.application.signing.issuer_profile import load_issuer_profile, read_invoice_issuer
from invoicing.ports.services.invoice_xml import InvoiceXml
from invoicing.ports.state.state_store import StateStore

MEASUREMENT_NUMERIC_CODE = "00000000"


class InvoiceSizeGuard:
    def __init__(self, state: StateStore, xml: InvoiceXml) -> None:
        self._state = state
        self._xml = xml

    def validate(self, request: InvoiceRequest) -> None:
        if self.measure(request) > UNSIGNED_XML_BYTES:
            raise AdmissionError(DOCUMENT_TOO_LARGE)

    def measure(self, request: InvoiceRequest) -> int:
        issuer = read_invoice_issuer(load_issuer_profile(self._state, request.scope.target))
        number = request.number
        if number.sequential is None:
            number = replace(number, sequential=MAX_SEQUENTIAL)
        key = number.access_key(MEASUREMENT_NUMERIC_CODE)
        return len(self._xml.render(issuer, key, request.payload))
