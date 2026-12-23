import json
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from unittest.mock import patch

import pytest
from lxml import etree
from reportlab import rl_config

from invoicing.adapters.email.signed_invoice_fields import signed_invoice_fields
from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.adapters.signing.sri_invoice_xml import SCHEMAS, SriInvoiceXml
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.family_gate import REMISSION_GUIDE_ENABLED
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.domain.access_key import AccessKey
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.http_response import HttpResponse
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_changes import StateChanges
from tests.acceptance import test_withholding_delivery as workers
from tests.acceptance.test_authorization_poller import _authorize_queue
from tests.acceptance.test_credit_note import _delivery_source, _delivery_worker, _intent_for
from tests.acceptance.test_delivery_guards import GuardRig
from tests.acceptance.test_delivery_safety import RECIPIENT
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_invoice_correction import _process_revision, _submit_correction
from tests.acceptance.test_series_turn import CUT, SERIES, START
from tests.acceptance.test_sign_invoice import ISSUER, SigningTestRig
from tests.acceptance.test_withholding_schema import PAYLOAD, _post, _sign_admitted
from tests.fakes.authorized_document import authorize_received as _authorize_received
from tests.fakes.authorized_document import revision_xml as _revision_xml
from tests.fakes.authorized_document import signed_xml as _signed_xml
from tests.fakes.soap_receiver import reception_sequence

rig = workers.rig
delivery = workers.delivery

DETAIL: dict[str, JsonValue] = {"descripcion": "CAJA SINTETICA", "cantidad": "2.123456"}
DESTINATION: dict[str, JsonValue] = {
    "identificacionDestinatario": "SYNTH-06",
    "razonSocialDestinatario": "DESTINO SINTETICO",
    "dirDestinatario": "BODEGA NORTE",
    "motivoTraslado": "CONSIGNACION",
    "ruta": "RUTA UNO",
    "detalles": [DETAIL],
}
SUPPORT: dict[str, JsonValue] = {
    "codDocSustento": "01",
    "numDocSustento": "001-002-000000001",
    "fechaEmisionDocSustento": "09/12/2026",
}
GUIDE: dict[str, JsonValue] = {
    "documentType": "06",
    "externalId": "synthetic-guide",
    "estab": "001",
    "ptoEmi": "001",
    "secuencial": "000000007",
    "fechaEmision": "10/12/2026",
    "dirPartida": "BODEGA SUR",
    "razonSocialTransportista": "CARGA SINTETICA",
    "tipoIdentificacionTransportista": "06",
    "rucTransportista": "SYNTH-CARRIER",
    "placa": "ABC1234",
    "fechaIniTransporte": "11/12/2026",
    "fechaFinTransporte": "12/12/2026",
    "destinatarios": [{**DESTINATION, **SUPPORT}],
    "deliveryEmail": RECIPIENT,
}
EXTRA: dict[str, JsonValue] = {"nombre": "Lote", "valor": "ABC"}


def _guide(
    rig: SigningTestRig, payload: dict[str, JsonValue] = GUIDE, scope: AdmissionScope = SCOPE
) -> HttpResponse:
    return _post(rig, payload, scope, route="waybills")


def _enable(rig: SigningTestRig) -> None:
    rig.patch_profile(StateChanges(assign={REMISSION_GUIDE_ENABLED: True}))


@pytest.mark.arch("§2 §7.2")
def test_withholding_xml_bytes_remain_unchanged() -> None:
    key = InvoiceNumber.read(SCOPE, PAYLOAD, "07").access_key("12345678")
    assert (
        sha256(SriInvoiceXml().render(ISSUER, key, PAYLOAD)).hexdigest()
        == "e599ef413d2a12c05f26549758807c794e74088532185507bdf563a832f5eef9"
    )


@pytest.mark.arch("§6 §9 P-07")
def test_guide_gate_and_replay_are_scoped(rig: SigningTestRig) -> None:
    disabled = _guide(rig)
    assert (disabled.status_code, json.loads(disabled.body)) == (
        403,
        {"code": "REMISSION_GUIDE_DISABLED"},
    )
    _enable(rig)
    assert _guide(rig, scope=replace(SCOPE, issuer_id="other")).status_code == 403
    assert (
        _guide(rig, scope=replace(SCOPE, environment=FiscalEnvironment.PRODUCTION)).status_code
        == 403
    )
    admitted = _guide(rig)
    assert admitted.status_code == 202
    repeated = _guide(rig)
    assert repeated.headers["Idempotent-Replay"] == "true" and repeated.body == admitted.body


@pytest.mark.arch("§2 §4.1")
@pytest.mark.parametrize(
    ("changes", "error"),
    [
        pytest.param({"fechaIniTransporte": "09/12/2026"}, "INVALID_REQUEST", id="before-issue"),
        ({"fechaFinTransporte": "10/12/2026"}, "INVALID_REQUEST"),
        ({"tipoIdentificacionTransportista": "07"}, "INVALID_REQUEST"),
        ({"tipoIdentificacionTransportista": "08"}, "REMISSION_FOREIGN_CARRIER_NOT_SUPPORTED"),
        ({"rise": None}, "INVALID_REQUEST"),
        ({"destinatarios": []}, "INVALID_REQUEST"),
        pytest.param(
            {"destinatarios": [DESTINATION, DESTINATION]},
            "REMISSION_MULTIPLE_RECIPIENTS_NOT_SUPPORTED",
            id="multiple",
        ),
    ],
)
def test_guide_rejects_invalid_transport_before_anchor(
    rig: SigningTestRig, changes: dict[str, JsonValue], error: str
) -> None:
    _enable(rig)
    rejected = _guide(rig, {**GUIDE, **changes})
    assert (rejected.status_code, json.loads(rejected.body)) == (
        400 if error == "INVALID_REQUEST" else 422,
        {"code": error},
    )
    assert not rig.series.objects.list_prefix("admissions/", limit=1).objects


@pytest.mark.arch("§2 §4.1")
@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"codDocSustento": "01"}, 400),
        ({"numAutDocSustento": "1" * 10}, 400),
        ({**SUPPORT, "codDocSustento": "02"}, 422),
        ({**SUPPORT, "numDocSustento": "001002000000001"}, 400),
        ({**SUPPORT, "numAutDocSustento": "1" * 11}, 400),
        ({**SUPPORT, "codDocSustento": "03", "numAutDocSustento": "1" * 37}, 202),
        ({"detalles": [{**DETAIL, "cantidad": "1.1234567"}]}, 400),
        ({"detalles": [{**DETAIL, "precioUnitario": "1.00"}]}, 400),
        ({"detalles": [{**DETAIL, "detallesAdicionales": [EXTRA] * 4}]}, 400),
        ({"detalles": [{**DETAIL, "detallesAdicionales": [EXTRA] * 3}]}, 202),
    ],
)
def test_guide_support_and_goods_contract(
    rig: SigningTestRig, changes: dict[str, JsonValue], status: int
) -> None:
    _enable(rig)
    posted = _guide(rig, {**GUIDE, "destinatarios": [{**DESTINATION, **changes}]})
    assert posted.status_code == status
    if status == 422:
        assert json.loads(posted.body) == {"code": "REMISSION_SUPPORT_NOT_SUPPORTED"}


@pytest.mark.arch("§2.2 §4.1")
def test_guide_uses_continental_midnight(rig: SigningTestRig) -> None:
    _enable(rig)
    rig.series.clock.advance(
        START + timedelta(days=1, hours=5, minutes=30) - rig.series.clock.now()
    )
    future = _guide(
        rig, {**GUIDE, "fechaEmision": "12/12/2026", "fechaIniTransporte": "12/12/2026"}
    )
    assert (future.status_code, json.loads(future.body)) == (400, {"code": "INVALID_REQUEST"})
    assert _guide(rig, {**GUIDE, "fechaEmision": "11/12/2026"}).status_code == 202


@pytest.fixture
def guide_id(rig: SigningTestRig) -> str:
    _authorize_queue(rig)
    _enable(rig)
    rig.series.initializer.execute(replace(SERIES, document_type="06"), replace(CUT, sequential=6))
    return _sign_admitted(rig, _guide(rig))


@pytest.mark.arch("§2 §7.2 §7.3")
def test_guide_signs_the_rendered_110_schema(rig: SigningTestRig, guide_id: str) -> None:
    key = rig.access_key(guide_id)
    assert AccessKey.decode(key).document_type == "06"
    assert str(rig.series.attributes(document_header_key(guide_id))["seriesKey"]).endswith("#06")
    signed = _signed_xml(rig, guide_id)
    root = etree.fromstring(signed)
    etree.XMLSchema(etree.parse(str(SCHEMAS / "GuiaRemision_V1.1.0.xsd"))).assertValid(root)
    rig.xml.validate_signed(signed, key)
    assert root.get("version") == "1.1.0" and root.find("infoGuiaRemision/rise") is None
    assert root.findtext("infoTributaria/contribuyenteRimpe")
    assert root.findtext(".//cantidad") == "2.123456"


@pytest.mark.arch("§2 §10.5")
def test_guide_ride_describes_transport_and_goods(rig: SigningTestRig, guide_id: str) -> None:
    with patch.object(rl_config, "pageCompression", 0):
        pdf = InvoiceRide().render(_signed_xml(rig, guide_id))
    assert all(
        text.encode() in pdf
        for text in (
            "CARGA SINTETICA",
            "ABC1234",
            "11/12/2026",
            "12/12/2026",
            "BODEGA SUR",
            "DESTINO SINTETICO",
            "BODEGA NORTE",
            "CONSIGNACION",
            "RUTA UNO",
            "Factura",
            "001-002-000000001",
            "CAJA SINTETICA",
            "2.123456",
            "RUC Proveedor",
        )
    )


@pytest.mark.arch("§9 §10.3 §10.5")
def test_guide_delivery_shows_transport_start_without_currency(
    rig: SigningTestRig, delivery: GuardRig, guide_id: str
) -> None:
    reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    workers._dispatch_signed(rig, guide_id)
    _authorize_received(rig, guide_id, 1)
    source = _delivery_source(rig)
    outbox, worker = _delivery_worker(delivery, source, workers._published_email(delivery, source))
    operation = DeliveryOperation.INITIAL
    intent = _intent_for(rig, guide_id, operation)
    assert outbox.publish_pending(intent, SCOPE.environment)
    assert worker.process(intent, SCOPE.environment, 1, operation) == OutboxEffectOutcome.APPLIED
    delivery.sender.send.assert_called_once()
    sent = delivery.sender.send.call_args.args[0]
    assert sent.recipient == RECIPIENT and "DESTINO SINTETICO" in sent.content.text
    assert "Inicio del traslado: 11/12/2026" in sent.content.text
    assert "11/12/2026" in sent.content.html and "USD" not in sent.content.html + sent.content.text
    fields = signed_invoice_fields(_signed_xml(rig, guide_id), authorized=True)
    assert fields.total == "" and fields.issue_date == "10/12/2026"


@pytest.mark.arch("§4.1 §7.2 §9 P-05")
@pytest.mark.parametrize("enabled", [True, False], ids=["corrected", "disabled"])
def test_guide_correction_keeps_key_and_checks_gate(
    rig: SigningTestRig, guide_id: str, enabled: bool
) -> None:
    key = rig.access_key(guide_id)
    reception_sequence(rig, SriReception(ReceptionStatus.RETURNED, ("35",)))
    workers._dispatch_signed(rig, guide_id)
    rig.patch_profile(
        StateChanges(assign={"correctionEnabled": True, REMISSION_GUIDE_ENABLED: enabled})
    )
    before = rig.series.objects.list_prefix("admissions/", limit=20).objects
    corrected = _submit_correction(rig, guide_id, "guide-fix", {**GUIDE, "placa": "XYZ5678"})
    if not enabled:
        assert (corrected.status_code, json.loads(corrected.body)) == (
            403,
            {"code": "REMISSION_GUIDE_DISABLED"},
        )
        assert rig.series.objects.list_prefix("admissions/", limit=20).objects == before
        return
    assert corrected.status_code == 202 and json.loads(corrected.body)["revision"] == 2
    reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    _process_revision(rig, guide_id)
    _authorize_received(rig, guide_id, 2)
    assert rig.access_key(guide_id) == key and b"<placa>XYZ5678</placa>" in _revision_xml(rig, key)
    assert (
        rig.series.attributes(document_header_key(guide_id))["fiscalStatus"]
        == FiscalStatus.AUTHORIZED
    )
