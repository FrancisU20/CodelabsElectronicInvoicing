import json
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from unittest.mock import patch

import pytest
from lxml import etree
from reportlab import rl_config

from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.adapters.signing.scoped_xml_signer import _check_xml_identity
from invoicing.adapters.signing.sri_invoice_xml import SCHEMAS, SriInvoiceXml
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.family_gate import PURCHASE_SETTLEMENT_ENABLED
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.ride_artifact import ride_key
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.domain.access_key import AccessKey
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.handlers.http_request import HttpRequest
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.signing_request import SigningRequest
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.acceptance import test_withholding_delivery as workers
from tests.acceptance.test_authorization_poller import _authorize_queue
from tests.acceptance.test_credit_note import _delivery_source, _delivery_worker, _intent_for
from tests.acceptance.test_debit_note import NOTE
from tests.acceptance.test_delivery_guards import GuardRig
from tests.acceptance.test_delivery_safety import RECIPIENT
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_invoice_correction import _process_revision, _submit_correction
from tests.acceptance.test_series_turn import CUT, SERIES, START
from tests.acceptance.test_sign_invoice import ISSUER, PAYLOAD, SigningTestRig
from tests.acceptance.test_withholding_schema import _post, _sign_admitted
from tests.fakes.authorized_document import authorize_received as _authorize_received
from tests.fakes.authorized_document import signed_xml as _signed_xml
from tests.fakes.soap_receiver import reception_sequence

rig = workers.rig
delivery = workers.delivery
ROUTE = "purchase-settlements"
SETTLEMENT: dict[str, JsonValue] = {
    **{
        field: value
        for field, value in PAYLOAD.items()
        if not field.endswith("Comprador") and field != "placa"
    },
    "documentType": "03",
    "externalId": "settlement-demo",
    "tipoIdentificacionProveedor": "06",
    "razonSocialProveedor": "VENDEDOR SINTETICO",
    "identificacionProveedor": "SYNTH-SUPPLIER",
    "direccionProveedor": "BODEGA NORTE",
    "purchaseReason": "LOCAL_NON_ISSUING_SUPPLIER",
    "deliveryEmail": RECIPIENT,
}


def _enable(rig: SigningTestRig) -> None:
    rig.patch_profile(StateChanges(assign={PURCHASE_SETTLEMENT_ENABLED: True}))
    rig.series.initializer.execute(replace(SERIES, document_type="03"), CUT)


@pytest.mark.arch("§2 §7.2")
def test_debit_xml_bytes_remain_unchanged() -> None:
    key = InvoiceNumber.read(SCOPE, NOTE, "05").access_key("12345678")
    payload = {
        **NOTE,
        "numDocModificado": "001-001-000001042",
        "fechaEmisionDocSustento": "10/12/2026",
    }
    assert (
        sha256(SriInvoiceXml().render(ISSUER, key, payload)).hexdigest()
        == "790c966d47f05db8d6b5b8978f19dcf0baff08508037bcad9e249e6122e1afe4"
    )


@pytest.mark.arch("§6 §9 P-07")
def test_settlement_gate_is_strict_and_scoped(rig: SigningTestRig) -> None:
    other_scope = replace(SCOPE, issuer_id="other")
    rig.patch_profile(StateChanges(assign={PURCHASE_SETTLEMENT_ENABLED: 1}))
    disabled = _post(rig, SETTLEMENT, route=ROUTE)
    assert (disabled.status_code, json.loads(disabled.body)) == (
        403,
        {"code": "PURCHASE_SETTLEMENT_DISABLED"},
    )
    _enable(rig)
    assert _post(rig, SETTLEMENT, other_scope, route=ROUTE).status_code == 403
    assert not rig.series.objects.list_prefix("admissions/", limit=1).objects


@pytest.mark.arch("§1.1 §4.1 §10.3")
@pytest.mark.parametrize("mode", ["absent", "enabled", "correction"])
def test_production_blocks_settlement_before_reservation(rig: SigningTestRig, mode: str) -> None:
    scope = replace(SCOPE, environment=FiscalEnvironment.PRODUCTION)
    if mode != "absent":
        key = StateKey(f"ISSUER#{scope.issuer_id}", "PROFILE#PRODUCTION")
        rig.series.state.transact((StatePut(StateItem(key, {PURCHASE_SETTLEMENT_ENABLED: True})),))
    if mode == "correction":
        body = json.dumps({"document": SETTLEMENT, "baseRevision": 1, "correctionId": "change"})
        request = HttpRequest(
            "POST", "/v1/documents/example/corrections", {"Idempotency-Key": "change"}, body
        )
        blocked = rig.series.invoice.correct(scope, "0" * 26, request)
    else:
        blocked = _post(rig, SETTLEMENT, scope, route=ROUTE)
    assert (blocked.status_code, json.loads(blocked.body)) == (
        403,
        {"code": "PURCHASE_SETTLEMENT_PRODUCTION_BLOCKED"},
    )
    assert not rig.series.objects.list_prefix("admissions/", limit=1).objects


@pytest.mark.arch("§9 §10.3")
def test_signer_rejects_production_settlement() -> None:
    scope = replace(SCOPE, environment=FiscalEnvironment.PRODUCTION)
    key = InvoiceNumber.read(scope, SETTLEMENT, "03").access_key("12345678")
    unsigned = SriInvoiceXml().render(ISSUER, key, SETTLEMENT)
    request = SigningRequest("synthetic", scope.issuer_id, scope.environment, unsigned, 1)
    with pytest.raises(SigningError) as rejected:
        _check_xml_identity(request, key)
    assert rejected.value.code == SigningErrorCode.DOCUMENT_TYPE_NOT_ALLOWED


@pytest.mark.arch("§2 §4.1")
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        (None, "INVALID_REQUEST"),
        ({"tipoIdentificacionProveedor": "04"}, "PURCHASE_SETTLEMENT_RUC_SUPPLIER_NOT_SUPPORTED"),
        ({"razonSocialComprador": "X"}, "INVALID_REQUEST"),
        ({"tipoIdentificacionProveedor": "07"}, "INVALID_REQUEST"),
        (
            {"tipoIdentificacionProveedor": "08"},
            "PURCHASE_SETTLEMENT_FOREIGN_SUPPLIER_NOT_SUPPORTED",
        ),
        ({"reembolsos": []}, "PURCHASE_SETTLEMENT_REIMBURSEMENT_NOT_SUPPORTED"),
        ({"codDocReembolso": "41"}, "PURCHASE_SETTLEMENT_REIMBURSEMENT_NOT_SUPPORTED"),
        ({"purchaseReason": None}, "INVALID_REQUEST"),
        ({"direccionProveedor": "X" * 301}, "INVALID_REQUEST"),
        ({"direccionProveedor": 5}, "INVALID_REQUEST"),
        ({"pagos": [{"formaPago": "01", "total": "1.14"}]}, "INVALID_REQUEST"),
        ({"total": "1.14", "pagos": [{"formaPago": "01", "total": "1.14"}]}, "INVALID_REQUEST"),
        ({"fechaEmision": "11/12/2026"}, "INVALID_REQUEST"),
    ],
    ids=[
        "missing-address",
        "ruc",
        "buyer-field",
        "consumer",
        "foreign",
        "expenses",
        "support",
        "reason",
        "long-address",
        "numeric-address",
        "payment",
        "total",
        "future",
    ],
)
def test_settlement_policy_before_anchor(
    rig: SigningTestRig, changes: dict[str, JsonValue] | None, code: str
) -> None:
    _enable(rig)
    payload = SETTLEMENT.copy()
    if changes is None:
        del payload["direccionProveedor"]
    else:
        payload.update(changes)
    rejected = _post(rig, payload, route=ROUTE)
    assert (rejected.status_code, json.loads(rejected.body)) == (
        400 if code == "INVALID_REQUEST" else 422,
        {"code": code},
    )
    assert not rig.series.objects.list_prefix("admissions/", limit=1).objects


@pytest.mark.arch("§6.2 §7.2")
@pytest.mark.parametrize("kind", ["05", "06"])
def test_settlement_midnight_and_replay(rig: SigningTestRig, kind: str) -> None:
    _enable(rig)
    rig.series.clock.advance(
        START + timedelta(days=1, hours=5, minutes=30) - rig.series.clock.now()
    )
    payload = {**SETTLEMENT, "fechaEmision": "11/12/2026", "tipoIdentificacionProveedor": kind}
    admitted = _post(rig, payload, route=ROUTE)
    assert admitted.status_code == 202
    rig.patch_profile(StateChanges(assign={PURCHASE_SETTLEMENT_ENABLED: False}))
    replay = _post(rig, payload, route=ROUTE)
    assert replay.headers["Idempotent-Replay"] == "true" and replay.body == admitted.body


def _signed(rig: SigningTestRig, payload: dict[str, JsonValue]) -> str:
    _enable(rig)
    _authorize_queue(rig)
    return _sign_admitted(rig, _post(rig, payload, route=ROUTE))


@pytest.mark.arch("§2 §7.2 §7.3 §10")
def test_settlement_schema_signature_series_and_ride(rig: SigningTestRig) -> None:
    document = _signed(rig, SETTLEMENT)
    key = rig.access_key(document)
    assert AccessKey.decode(key).document_type == "03"
    assert str(rig.series.attributes(document_header_key(document))["seriesKey"]).endswith("#03")
    signed = _signed_xml(rig, document)
    root = etree.fromstring(signed)
    etree.XMLSchema(etree.parse(str(SCHEMAS / "LiquidacionCompra_V1.1.0.xsd"))).assertValid(root)
    rig.xml.validate_signed(signed, key)
    assert root.findtext("infoLiquidacionCompra/razonSocialProveedor") == "VENDEDOR SINTETICO"
    with patch.object(rl_config, "pageCompression", 0):
        pdf = InvoiceRide().render(signed)
    assert all(
        field in pdf
        for field in (
            b"VENDEDOR SINTETICO",
            b"SYNTH-SUPPLIER",
            b"BODEGA NORTE",
            b"RUC Proveedor",
            b"1.15",
            b"SERVICIO SINTETICO",
            b"Forma de pago",
        )
    )


@pytest.mark.arch("§10.3 §10.5")
@pytest.mark.parametrize("email", [True, False], ids=["email", "physical"])
def test_settlement_uses_shared_delivery(
    rig: SigningTestRig, delivery: GuardRig, email: bool
) -> None:
    document = _signed(rig, {**SETTLEMENT, "deliveryEmail": RECIPIENT if email else None})
    reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    workers._dispatch_signed(rig, document)
    _authorize_received(rig, document, 1)
    source = _delivery_source(rig)
    outbox, worker = _delivery_worker(delivery, source, workers._published_email(delivery, source))
    operation = DeliveryOperation.INITIAL
    intent = _intent_for(rig, document, operation)
    assert outbox.publish_pending(intent, SCOPE.environment)
    assert worker.process(intent, SCOPE.environment, 1, operation) == OutboxEffectOutcome.APPLIED
    archived = delivery.journal.restore(DocumentProgress(SCOPE.target, document, 1), "initial-rev1")
    assert archived is not None
    ride = delivery.objects.get(ride_key(archived.progress, authorized=True))
    assert ride is not None and ride.content.startswith(b"%PDF-")
    if not email:
        delivery.sender.send.assert_not_called()
        assert delivery.journal.recorded(archived) == DeliveryStatus.PHYSICAL_DELIVERY
        return
    assert archived.authorized
    delivery.sender.send.assert_called_once()
    sent = delivery.sender.send.call_args.args[0]
    assert (
        sent.recipient == RECIPIENT and "Liquidación de compra electrónica" in sent.content.subject
    )
    assert "VENDEDOR SINTETICO" in sent.content.text and "USD 1.15" in sent.content.html


@pytest.mark.arch("§4.1 §7.2 P-05")
@pytest.mark.parametrize("enabled", [True, False], ids=["corrected", "disabled"])
def test_settlement_correction_preserves_identity(rig: SigningTestRig, enabled: bool) -> None:
    document = _signed(rig, SETTLEMENT)
    key = rig.access_key(document)
    reception_sequence(rig, SriReception(ReceptionStatus.RETURNED, ("35",)))
    workers._dispatch_signed(rig, document)
    rig.patch_profile(
        StateChanges(assign={"correctionEnabled": True, PURCHASE_SETTLEMENT_ENABLED: enabled})
    )
    corrected = _submit_correction(
        rig, document, "settlement-change", {**SETTLEMENT, "direccionProveedor": "BODEGA SUR"}
    )
    if not enabled:
        assert (corrected.status_code, json.loads(corrected.body)) == (
            403,
            {"code": "PURCHASE_SETTLEMENT_DISABLED"},
        )
        return
    assert corrected.status_code == 202 and json.loads(corrected.body)["revision"] == 2
    reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    _process_revision(rig, document)
    _authorize_received(rig, document, 2)
    assert rig.access_key(document) == key
