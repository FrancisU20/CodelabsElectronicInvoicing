import json
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from unittest.mock import patch

import pytest
from lxml import etree
from reportlab import rl_config

from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.adapters.signing.sri_invoice_xml import SCHEMAS, SriInvoiceXml
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.close_rejected_case import CloseRejectedCase
from invoicing.application.admission.family_gate import DEBIT_NOTE_ENABLED
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.document_actions.cancellation_state import CancellationState
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.domain.access_key import AccessKey
from invoicing.domain.dispatch.correction_class import CorrectionClass
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.m2m_route import CANCELLATIONS
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation
from tests.acceptance import test_document_actions as actions
from tests.acceptance import test_withholding_delivery as workers
from tests.acceptance.test_credit_note import (
    CREDIT_BUYER,
    SEQUENCE,
    SOURCE,
    _authorized_invoice,
    _delivery_source,
    _delivery_worker,
    _intent_for,
    _process_fiscal,
    _source,
)
from tests.acceptance.test_delivery_guards import GuardRig
from tests.acceptance.test_delivery_safety import RECIPIENT
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_invoice_correction import _process_revision, _submit_correction
from tests.acceptance.test_remission_guide import GUIDE
from tests.acceptance.test_series_turn import CUT, SERIES, START
from tests.acceptance.test_sign_invoice import ISSUER, PAYLOAD, SigningTestRig
from tests.acceptance.test_withholding_schema import _post, _sign_admitted
from tests.fakes.authorized_document import authorize_received as _authorize_received
from tests.fakes.authorized_document import revision_xml as _revision_xml
from tests.fakes.authorized_document import signed_xml as _signed_xml
from tests.fakes.soap_receiver import reception_sequence

rig = workers.rig
delivery = workers.delivery
TAX: dict[str, JsonValue] = {
    "codigo": "2",
    "codigoPorcentaje": "4",
    "tarifa": "15",
    "baseImponible": "2.00",
    "valor": "0.30",
}
PAYMENT: dict[str, JsonValue] = {"formaPago": "20", "total": "2.30"}
NOTE: dict[str, JsonValue] = {
    **CREDIT_BUYER,
    "documentType": "05",
    "externalId": "synthetic-debit",
    "estab": "001",
    "ptoEmi": "001",
    "secuencial": SEQUENCE,
    "fechaEmision": "10/12/2026",
    "totalSinImpuestos": "2.00",
    "valorTotal": "2.30",
    "impuestos": [TAX],
    "pagos": [PAYMENT],
    "motivos": [{"razon": "INTERES", "valor": "1.50"}, {"razon": "RECARGO", "valor": "0.50"}],
    "deliveryEmail": RECIPIENT,
}


@pytest.fixture
def invoice(rig: SigningTestRig) -> str:
    rig.patch_profile(StateChanges(assign={DEBIT_NOTE_ENABLED: True}))
    rig.series.initializer.execute(replace(SERIES, document_type="05"), CUT)
    return _authorized_invoice(rig)


def _debit(
    rig: SigningTestRig, invoice: str, scope: AdmissionScope = SCOPE, /, **changes: JsonValue
) -> HttpResponse:
    return _post(
        rig, {**NOTE, "modifiedDocumentId": invoice, **changes}, scope, route="debit-notes"
    )


@pytest.mark.arch("§2 §7.2")
def test_guide_bytes_stay_unchanged() -> None:
    key = InvoiceNumber.read(SCOPE, GUIDE, "06").access_key("12345678")
    assert (
        sha256(SriInvoiceXml().render(ISSUER, key, GUIDE)).hexdigest()
        == "b6a72644f8863dd8a00ccc6f06b76710a6f47657f429cd462cdfe97b12d7568d"
    )


@pytest.mark.arch("§6 §9 P-07")
def test_debit_gate_and_replay(rig: SigningTestRig, invoice: str) -> None:
    rig.patch_profile(StateChanges(assign={DEBIT_NOTE_ENABLED: False}))
    disabled = _debit(rig, invoice)
    assert (disabled.status_code, json.loads(disabled.body)["code"]) == (403, "DEBIT_NOTE_DISABLED")
    rig.patch_profile(StateChanges(assign={DEBIT_NOTE_ENABLED: True}))
    assert _debit(rig, invoice, replace(SCOPE, issuer_id="other")).status_code == 403
    assert (
        _debit(rig, invoice, replace(SCOPE, environment=FiscalEnvironment.PRODUCTION)).status_code
        == 403
    )
    admitted = _debit(rig, invoice)
    replay = _debit(rig, invoice)
    assert (
        admitted.status_code == 202
        and replay.body == admitted.body
        and replay.headers["Idempotent-Replay"] == "true"
    )
    fields = rig.series.attributes(document_header_key(invoice))
    assert fields["reservedCreditCents"] == 0 and fields["reservedDebitCents"] == 230


@pytest.mark.arch("§2 §4.1")
@pytest.mark.parametrize(
    "changes,code",
    [
        ({"modifiedDocumentId": "0" * 26}, "MODIFIED_DOCUMENT_NOT_FOUND"),
        ({"razonSocialComprador": "OTHER"}, "MODIFIED_DOCUMENT_BUYER_MISMATCH"),
        ({"impuestos": [{**TAX, "codigoPorcentaje": "3"}]}, "MODIFIED_DOCUMENT_TAX_RATE_MISMATCH"),
        ({"fechaEmision": "09/12/2026"}, "INVALID_REQUEST"),
        ({"valorTotal": "2.31", "pagos": [{**PAYMENT, "total": "2.31"}]}, "INVALID_REQUEST"),
        ({"motivos": [{"razon": "INTERES", "valor": "1.00"}]}, "INVALID_REQUEST"),
        ({"impuestos": [{**TAX, "baseImponible": "2.01"}]}, "INVALID_REQUEST"),
        (
            {
                "impuestos": [{**TAX, "valor": "0.31"}],
                "valorTotal": "2.31",
                "pagos": [{**PAYMENT, "total": "2.31"}],
            },
            "INVALID_REQUEST",
        ),
        ({"pagos": [{**PAYMENT, "total": "2.29"}]}, "INVALID_REQUEST"),
        ({"pagos": [{**PAYMENT, "plazo": "1"}]}, "INVALID_REQUEST"),
        ({"numDocModificado": "001-001-000000001"}, "INVALID_REQUEST"),
    ],
    ids=[
        "source",
        "buyer",
        "rate",
        "before",
        "total",
        "reason",
        "base",
        "tax",
        "payment",
        "term",
        "forged",
    ],
)
def test_debit_rejects_invalid_input(
    rig: SigningTestRig, invoice: str, changes: dict[str, JsonValue], code: str
) -> None:
    before = rig.series.objects.list_prefix("admissions/", limit=20).objects
    rejected = _debit(rig, invoice, **changes)
    assert (rejected.status_code, json.loads(rejected.body).get("code")) == (
        {"INVALID_REQUEST": 400, "MODIFIED_DOCUMENT_NOT_FOUND": 404}.get(code, 422),
        code,
    )
    assert rig.series.objects.list_prefix("admissions/", limit=20).objects == before


@pytest.mark.arch("§2 §4.1")
def test_debit_blocks_final_consumer(rig: SigningTestRig) -> None:
    buyer = {field: PAYLOAD[field] for field in CREDIT_BUYER}
    original = _authorized_invoice(rig, buyer)
    rig.patch_profile(StateChanges(assign={DEBIT_NOTE_ENABLED: True}))
    rejected = _debit(rig, original, **buyer)
    assert (rejected.status_code, json.loads(rejected.body).get("code")) == (
        422,
        "DEBIT_NOTE_FINAL_CONSUMER_NOT_SUPPORTED",
    )


@pytest.mark.arch("§2 §4.1")
def test_debit_continental_midnight(rig: SigningTestRig, invoice: str) -> None:
    rig.series.clock.advance(
        START + timedelta(days=1, hours=5, minutes=30) - rig.series.clock.now()
    )
    assert _debit(rig, invoice, fechaEmision="12/12/2026").status_code == 400
    assert _debit(rig, invoice, fechaEmision="11/12/2026").status_code == 202


@pytest.mark.arch("§4.1 §6")
def test_debit_rejects_cancellation_pending(rig: SigningTestRig, invoice: str) -> None:
    assert actions._post(rig, invoice, CANCELLATIONS, actions.CANCEL).status_code == 202
    rejected = _debit(rig, invoice)
    assert (rejected.status_code, json.loads(rejected.body).get("code")) == (
        422,
        "MODIFIED_DOCUMENT_CANCELLATION_PENDING",
    )


@pytest.fixture
def debit_id(rig: SigningTestRig, invoice: str) -> str:
    return _sign_admitted(rig, _debit(rig, invoice))


@pytest.mark.arch("§4.1 §6")
def test_debit_blocks_cancellation_until_closed(
    rig: SigningTestRig, invoice: str, debit_id: str
) -> None:
    reception_sequence(rig, SriReception(ReceptionStatus.RETURNED, ("35",)))
    workers._dispatch_signed(rig, debit_id)
    rejected = actions._post(rig, invoice, CANCELLATIONS, actions.CANCEL)
    assert (rejected.status_code, json.loads(rejected.body).get("code")) == (
        422,
        "DOCUMENT_HAS_DEBIT_NOTES",
    )
    close = CloseRejectedCase(rig.series.state, rig.series.clock)
    assert close.execute(
        SCOPE.target, debit_id, CorrectionClass.CORRECTABLE, "test-case", operator="synthetic"
    )
    assert rig.series.attributes(document_header_key(invoice))["reservedDebitCents"] == 0


@pytest.mark.arch("§2 §7.2 §7.3")
def test_debit_signs_schema_and_series(rig: SigningTestRig, debit_id: str) -> None:
    key = rig.access_key(debit_id)
    assert AccessKey.decode(key).document_type == "05"
    assert str(rig.series.attributes(document_header_key(debit_id))["seriesKey"]).endswith("#05")
    signed = _signed_xml(rig, debit_id)
    etree.XMLSchema(etree.parse(str(SCHEMAS / "NotaDebito_V1.0.0.xsd"))).assertValid(
        etree.fromstring(signed)
    )
    rig.xml.validate_signed(signed, key)


@pytest.mark.arch("§2 §10.5")
def test_debit_ride_lists_reasons(rig: SigningTestRig, debit_id: str) -> None:
    with patch.object(rl_config, "pageCompression", 0):
        pdf = InvoiceRide().render(_signed_xml(rig, debit_id))
    assert all(
        value in pdf
        for value in (
            b"INTERES",
            b"RECARGO",
            b"2.30",
            b"0.30",
            b"RUC Proveedor",
            b"COMPRADOR SINTETICO",
        )
    )


@pytest.mark.arch("§9 §10.3 §10.5")
def test_debit_delivery_shows_total(rig: SigningTestRig, delivery: GuardRig, debit_id: str) -> None:
    reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    workers._dispatch_signed(rig, debit_id)
    _authorize_received(rig, debit_id, 1)
    source = _delivery_source(rig)
    outbox, worker = _delivery_worker(delivery, source, workers._published_email(delivery, source))
    operation = DeliveryOperation.INITIAL
    intent = _intent_for(rig, debit_id, operation)
    assert outbox.publish_pending(intent, SCOPE.environment)
    assert worker.process(intent, SCOPE.environment, 1, operation) == OutboxEffectOutcome.APPLIED
    delivery.sender.send.assert_called_once()
    sent = delivery.sender.send.call_args.args[0]
    assert (
        sent.recipient == RECIPIENT
        and "USD 2.30" in sent.content.text
        and "USD 2.30" in sent.content.html
    )


@pytest.mark.arch("§4.1 §7.2 §9 P-05")
@pytest.mark.parametrize("variant", ["corrected", "disabled", "amount", "invoice"])
def test_debit_correction_keeps_key_and_checks_gate(
    rig: SigningTestRig, invoice: str, debit_id: str, variant: str
) -> None:
    key = rig.access_key(debit_id)
    reception_sequence(rig, SriReception(ReceptionStatus.RETURNED, ("35",)))
    workers._dispatch_signed(rig, debit_id)
    enabled = variant != "disabled"
    rig.patch_profile(StateChanges(assign={"correctionEnabled": True, DEBIT_NOTE_ENABLED: enabled}))
    before = rig.series.objects.list_prefix("admissions/", limit=20).objects
    corrected = _submit_correction(rig, debit_id, "debit-fix", _revision(invoice, variant))
    if variant != "corrected":
        expected = (422, "DOCUMENT_NOT_CORRECTABLE") if enabled else (403, "DEBIT_NOTE_DISABLED")
        assert (corrected.status_code, json.loads(corrected.body)) == (
            expected[0],
            {"code": expected[1]},
        )
        assert rig.series.objects.list_prefix("admissions/", limit=20).objects == before
        return
    assert rig.series.attributes(document_header_key(invoice))["reservedDebitCents"] == 230
    assert corrected.status_code == 202 and json.loads(corrected.body)["revision"] == 2
    reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    _process_revision(rig, debit_id)
    _authorize_received(rig, debit_id, 2)
    assert rig.access_key(debit_id) == key and b"<razon>AJUSTE</razon>" in _revision_xml(rig, key)
    assert (
        rig.series.attributes(document_header_key(debit_id))["fiscalStatus"]
        == FiscalStatus.AUTHORIZED
    )


@pytest.mark.arch("§6 §9 P-07")
@pytest.mark.parametrize("variant", ["issuer", "environment", "unsigned"])
def test_debit_checks_source_ownership_and_status(rig: SigningTestRig, variant: str) -> None:
    rig.patch_profile(StateChanges(assign={DEBIT_NOTE_ENABLED: True}))
    _source(rig, variant)
    rejected = _debit(rig, SOURCE)
    expected = (
        (422, "MODIFIED_DOCUMENT_NOT_AUTHORIZED")
        if variant == "unsigned"
        else (404, "MODIFIED_DOCUMENT_NOT_FOUND")
    )
    assert (rejected.status_code, json.loads(rejected.body).get("code")) == expected


@pytest.mark.arch("§4.1 §6")
def test_debit_reserved_during_cancellation_prevents_commit(
    rig: SigningTestRig, invoice: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = rig.series.state
    transact = state.transact

    def interleave(operations: tuple[StateOperation, ...]) -> None:
        if any(
            isinstance(operation, StatePatch) and operation.key == document_header_key(invoice)
            for operation in operations
        ):
            monkeypatch.setattr(state, "transact", transact)
            assert _debit(rig, invoice).status_code == 202
        transact(operations)

    monkeypatch.setattr(state, "transact", interleave)
    rejected = actions._post(rig, invoice, CANCELLATIONS, actions.CANCEL)
    assert (rejected.status_code, json.loads(rejected.body).get("code")) == (
        422,
        "DOCUMENT_HAS_DEBIT_NOTES",
    )


def _revision(invoice: str, variant: str) -> dict[str, JsonValue]:
    corrected: dict[str, JsonValue] = {
        **NOTE,
        "modifiedDocumentId": invoice,
        "motivos": [{"razon": "AJUSTE", "valor": "2.00"}],
    }
    if variant == "invoice":
        return {**corrected, "modifiedDocumentId": SOURCE}
    if variant == "amount":
        return {
            **corrected,
            "totalSinImpuestos": "4.00",
            "valorTotal": "4.60",
            "motivos": [{"razon": "AJUSTE", "valor": "4.00"}],
            "impuestos": [{**TAX, "baseImponible": "4.00", "valor": "0.60"}],
            "pagos": [{**PAYMENT, "total": "4.60"}],
        }
    return corrected


def _assert_invoice_released(rig: SigningTestRig, invoice: str) -> None:
    assert rig.series.attributes(document_header_key(invoice))["reservedDebitCents"] == 0
    assert (
        actions._post(
            rig, invoice, CANCELLATIONS, actions.CANCEL, transport="cancel-invoice"
        ).status_code
        == 202
    )


@pytest.mark.arch("§4.1 §6 §7.2")
@pytest.mark.parametrize("outcome", ["returned", "conflict"])
def test_debit_closed_without_authorization_releases_the_invoice(
    rig: SigningTestRig, invoice: str, outcome: str
) -> None:
    if outcome == "conflict":
        claim = replace(SERIES, document_type="05").claim(int(SEQUENCE))
        rig.series.objects.put_if_absent(claim, b'{"outcome":"VOIDED"}')
    admitted = _debit(rig, invoice)
    assert admitted.status_code == 202
    assert rig.series.attributes(document_header_key(invoice))["reservedDebitCents"] == 230
    if outcome == "returned":
        note = _sign_admitted(rig, admitted)
        reception_sequence(rig, SriReception(ReceptionStatus.RETURNED, ("35",)))
        workers._dispatch_signed(rig, note)
        assert (
            rig.series.attributes(document_header_key(note))["fiscalStatus"]
            == FiscalStatus.RETURNED
        )
        close = CloseRejectedCase(rig.series.state, rig.series.clock)
        assert close.execute(
            SCOPE.target, note, CorrectionClass.CORRECTABLE, "case-35", operator="synthetic"
        )
    else:
        note = json.loads(admitted.body)["id"]
        (intent,) = rig.series.intents(note)
        _process_fiscal(rig, intent)
        assert (
            rig.series.attributes(document_header_key(note))["fiscalStatus"]
            == FiscalStatus.CONFLICT
        )
    _assert_invoice_released(rig, invoice)


@pytest.mark.arch("§4.1 §6")
def test_confirmed_debit_cancellation_releases_the_invoice(
    rig: SigningTestRig, invoice: str, debit_id: str
) -> None:
    reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    workers._dispatch_signed(rig, debit_id)
    _authorize_received(rig, debit_id, 1)
    assert actions._post(rig, debit_id, CANCELLATIONS, actions.CANCEL).status_code == 202
    assert rig.series.attributes(document_header_key(invoice))["reservedDebitCents"] == 230
    confirmed = {
        **actions.CANCEL,
        "outcome": CancellationState.CONFIRMED,
        "evidenceRef": "portal-demo",
    }
    assert (
        actions._post(
            rig, debit_id, CANCELLATIONS, confirmed, transport="confirm-debit"
        ).status_code
        == 202
    )
    _assert_invoice_released(rig, invoice)


@pytest.mark.arch("§4.1 §6")
@pytest.mark.parametrize(
    "missing",
    [("buyerNameHash",), ("reservedDebitCents",), ("buyerNameHash", "reservedDebitCents")],
    ids=["name", "counter", "both"],
)
def test_debit_rejects_invoice_without_debit_snapshot(
    rig: SigningTestRig, invoice: str, missing: tuple[str, ...]
) -> None:
    patch_header = StatePatch(
        document_header_key(invoice), StateChanges(remove=frozenset(missing)), ()
    )
    rig.series.state.transact((patch_header,))
    before = rig.series.objects.list_prefix("admissions/", limit=20).objects
    rejected = _debit(rig, invoice)
    assert (rejected.status_code, json.loads(rejected.body)) == (
        422,
        {"code": "MODIFIED_DOCUMENT_NOT_DEBITABLE"},
    )
    assert rig.series.objects.list_prefix("admissions/", limit=20).objects == before
