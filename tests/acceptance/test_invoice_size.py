import json
from decimal import Decimal

import pytest

from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.application.admission.admission_records import admission_state_key, business_key
from invoicing.application.admission.admission_service import AdmissionService
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.admission.invoice_size_guard import InvoiceSizeGuard
from invoicing.application.admission.invoice_size_limits import (
    LAMBDA_SYNC_BYTES,
    SIGNING_MARGIN_BYTES,
    UNSIGNED_XML_BYTES,
)
from invoicing.domain.hashing.admission_key import AdmissionKey
from invoicing.domain.hashing.canonical_json import PayloadValue, canonical_json_bytes
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.ports.services.signer_wire import encode_request, encode_xml
from invoicing.ports.services.signing_request import SigningRequest
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_invoice_admission import BODY, SCOPE, _journal_root
from tests.acceptance.test_series_turn import START
from tests.acceptance.test_sign_invoice import ISSUER, PROFILE
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

LINE_COUNT = 2_000
DESCRIPTION_LIMIT = 300
SMALLER_INVOICE_MARGIN = 1_024


@pytest.mark.arch("§4.1 §6.2")
def test_admission_rejects_invoice_whose_xml_exceeds_limit() -> None:
    state, objects, renderer = MemoryStateStore(), MemoryObjectStore(), SriInvoiceXml()
    state.transact(
        (
            StatePut(
                StateItem(
                    PROFILE,
                    {
                        "ruc": ISSUER.ruc,
                        "businessName": ISSUER.business_name,
                        "headOffice": ISSUER.head_office,
                        "providerRuc": ISSUER.provider_ruc,
                        "accountingRequired": ISSUER.accounting_required,
                        "rimpeProfile": ISSUER.rimpe,
                    },
                )
            ),
        )
    )
    handler = InvoiceHandler(
        AdmissionService(
            objects,
            state,
            MemoryClock(START),
            MemoryFaultInjector(),
            observer=RecordingTransitionObserver(),
            validate_size=InvoiceSizeGuard(state, renderer).validate,
        ),
        _invoice_fields,
    )
    oversized = _invoice(("&" * DESCRIPTION_LIMIT,) * LINE_COUNT)
    assert len(oversized.encode()) < UNSIGNED_XML_BYTES
    denied = handler.post(SCOPE, "request-alpha", oversized)
    assert (denied.status_code, json.loads(denied.body)) == (413, {"code": "DOCUMENT_TOO_LARGE"})
    assert handler.post(SCOPE, "request-alpha", oversized) == denied
    assert objects.get(f"{_journal_root('request-alpha')}/anchor.json") is None
    admission = AdmissionKey(
        SCOPE.environment, SCOPE.issuer_id, SCOPE.client_id, "INVOICE", "request-alpha"
    )
    assert state.get_strong(admission_state_key(admission.encode())) is None
    assert state.get_strong(business_key(SCOPE.target, "sale-test")) is None

    guard = InvoiceSizeGuard(state, renderer)
    base = guard.measure(_request(_invoice(("x",) * LINE_COUNT)))
    remaining = UNSIGNED_XML_BYTES - SMALLER_INVOICE_MARGIN - base
    bounded = _invoice(tuple(map(lambda index: _description(index, remaining), range(LINE_COUNT))))
    assert guard.measure(_request(bounded)) == UNSIGNED_XML_BYTES - SMALLER_INVOICE_MARGIN
    assert handler.post(SCOPE, "request-alpha", bounded).status_code == 202


@pytest.mark.arch("§8 §9")
def test_worst_case_signer_envelopes_fit_lambda_limit() -> None:
    content = b"x" * (UNSIGNED_XML_BYTES + SIGNING_MARGIN_BYTES)
    request = SigningRequest("01TEST", SCOPE.issuer_id, SCOPE.environment, content, revision=1)

    assert len(canonical_json_bytes(encode_request(request))) < LAMBDA_SYNC_BYTES
    assert len(canonical_json_bytes({"signedXml": encode_xml(content)})) < LAMBDA_SYNC_BYTES


def _invoice(descriptions: tuple[str, ...]) -> str:
    payload = json.loads(BODY)
    line = payload["detalles"][0]
    total = format(Decimal(line["precioUnitario"]) * len(descriptions), ".2f")
    payload["detalles"] = [{**line, "descripcion": description} for description in descriptions]
    payload["pagos"][0]["total"] = total
    payload["total"] = total
    return json.dumps(payload)


def _description(index: int, remaining: int) -> str:
    increase = min(1_495, max(0, remaining - index * 1_495))
    escaped, plain = divmod(increase, 5)
    return "x" * (plain + 1) + "&" * escaped


def _invoice_fields(value: PayloadValue) -> dict[str, PayloadValue]:
    assert isinstance(value, dict)
    return value


def _request(encoded: str) -> InvoiceRequest:
    return InvoiceRequest.from_payload(SCOPE, "request-alpha", json.loads(encoded))
