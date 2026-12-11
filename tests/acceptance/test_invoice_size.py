import json
from decimal import Decimal
from unittest.mock import Mock

import pytest

from invoicing.adapters.signing.lambda_xml_signer import LambdaXmlSigner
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
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.composition import signer
from invoicing.domain.hashing.admission_key import AdmissionKey
from invoicing.domain.hashing.canonical_json import PayloadValue, canonical_json_bytes
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.ports.services.rimpe_profile import RimpeProfile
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
    state, objects, guard, handler = _setup()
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

    base = guard.measure(_request(_invoice(("x",) * LINE_COUNT)))
    remaining = UNSIGNED_XML_BYTES - SMALLER_INVOICE_MARGIN - base
    bounded = _invoice_with_expansion(remaining)
    assert guard.measure(_request(bounded)) == UNSIGNED_XML_BYTES - SMALLER_INVOICE_MARGIN
    over_boundary = _invoice_with_expansion(UNSIGNED_XML_BYTES + 1 - base)
    assert guard.measure(_request(over_boundary)) == UNSIGNED_XML_BYTES + 1
    answer = handler.post(SCOPE, "request-alpha", over_boundary)
    assert (answer.status_code, json.loads(answer.body)) == (413, {"code": "DOCUMENT_TOO_LARGE"})

    boundary = _invoice_with_expansion(UNSIGNED_XML_BYTES - base)
    assert guard.measure(_request(boundary)) == UNSIGNED_XML_BYTES
    assert handler.post(SCOPE, "request-alpha", boundary).status_code == 202
    assert (
        handler.post(SCOPE, "request-beta", bounded.replace("sale-test", "sale-next")).status_code
        == 202
    )


@pytest.mark.arch("§8 §9")
def test_worst_case_signer_envelopes_fit_lambda_limit() -> None:
    content = b"x" * (UNSIGNED_XML_BYTES + SIGNING_MARGIN_BYTES)
    request = SigningRequest("01TEST", SCOPE.issuer_id, SCOPE.environment, content, revision=1)

    assert len(canonical_json_bytes(encode_request(request))) < LAMBDA_SYNC_BYTES
    assert len(canonical_json_bytes({"signedXml": encode_xml(content)})) < LAMBDA_SYNC_BYTES


@pytest.mark.arch("§6.2")
def test_replay_of_admitted_invoice_is_not_rejected_by_admission_guard() -> None:
    state, _, _, handler = _setup()
    first = handler.post(SCOPE, "request-alpha", BODY)
    assert first.status_code == 202
    profile = state.get_strong(PROFILE)
    assert profile is not None
    state.transact(
        (StatePut(StateItem(PROFILE, {**profile.attributes, "rimpeProfile": "INVALID"})),)
    )

    replay = handler.post(SCOPE, "request-alpha", BODY)
    business_replay = handler.post(SCOPE, "request-beta", BODY)
    assert all(
        response.status_code == 202
        and response.headers["Idempotent-Replay"] == "true"
        and json.loads(response.body)["id"] == json.loads(first.body)["id"]
        for response in (replay, business_replay)
    )


@pytest.mark.arch("§4.1 §6.2")
def test_admission_rejects_an_xml_profile_that_is_not_enabled() -> None:
    _, objects, _, handler = _setup(RimpeProfile.POPULAR)
    answer = handler.post(SCOPE, "request-alpha", BODY)

    assert (answer.status_code, json.loads(answer.body)) == (
        422,
        {"code": "RIMPE_PROFILE_NOT_ENABLED"},
    )
    assert objects.get(f"{_journal_root('request-alpha')}/anchor.json") is None


@pytest.mark.arch("§8 §9")
def test_lambda_xml_signer_rejects_large_request_before_invoking() -> None:
    client = Mock()
    request = SigningRequest(
        "01TEST", SCOPE.issuer_id, SCOPE.environment, b"x" * LAMBDA_SYNC_BYTES, revision=1
    )
    with pytest.raises(SigningError, match=SigningErrorCode.INVALID_INVOICE):
        LambdaXmlSigner(client, "fixture-signer").sign(request)
    client.invoke.assert_not_called()


@pytest.mark.arch("§8 §9")
def test_signer_handler_rejects_large_response(monkeypatch: pytest.MonkeyPatch) -> None:
    handler = Mock()
    handler.handle.return_value = {"signedXml": "x" * LAMBDA_SYNC_BYTES}
    monkeypatch.setattr(signer, "_signer", lambda: (Mock(), handler))

    assert signer.handler({}, None) == {"code": "INVALID_INVOICE"}


def _setup(
    profile: RimpeProfile = ISSUER.rimpe,
) -> tuple[MemoryStateStore, MemoryObjectStore, InvoiceSizeGuard, InvoiceHandler]:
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
                        "rimpeProfile": profile,
                    },
                )
            ),
        )
    )
    guard = InvoiceSizeGuard(state, renderer)
    handler = InvoiceHandler(
        AdmissionService(
            objects,
            state,
            MemoryClock(START),
            MemoryFaultInjector(),
            observer=RecordingTransitionObserver(),
            validate_size=guard.validate,
        ),
        _invoice_fields,
    )
    return state, objects, guard, handler


def _invoice_with_expansion(remaining: int) -> str:
    return _invoice(tuple(map(lambda index: _description(index, remaining), range(LINE_COUNT))))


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
