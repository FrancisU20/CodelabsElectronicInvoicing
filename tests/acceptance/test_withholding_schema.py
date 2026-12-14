import json
from dataclasses import replace
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization.pkcs12 import load_key_and_certificates
from lxml import etree

from invoicing.adapters.signing.sri_invoice_xml import SCHEMAS, SriInvoiceXml
from invoicing.adapters.signing.sri_profile_signer import SriProfileSigner
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_service import AdmissionService
from invoicing.application.admission.invoice_size_guard import InvoiceSizeGuard
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.domain.access_key import AccessKey
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.ports.services.certificate_material import CertificateMaterial
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_key import StateKey
from tests.acceptance.test_credit_note import _intent_for, _process_fiscal
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_invoice_correction import _submit_correction
from tests.acceptance.test_series_turn import CUT, SERIES, START
from tests.acceptance.test_sign_invoice import ISSUER, SigningTestRig
from tests.acceptance.test_sign_invoice import identity as identity
from tests.acceptance.test_soap_dispatch import _receiver
from tests.fakes.memory_fault_injector import MemoryFaultInjector

RETENTION: dict[str, JsonValue] = {
    "codigo": "1",
    "codigoRetencion": "303",
    "baseImponible": "100.00",
    "porcentajeRetener": "10.00",
    "valorRetenido": "10.00",
}
SUPPORT: dict[str, JsonValue] = {
    "codSustento": "01",
    "codDocSustento": "01",
    "numDocSustento": "001001000000001",
    "fechaEmisionDocSustento": "01/12/2026",
    "pagoLocExt": "01",
    "totalSinImpuestos": "100.00",
    "importeTotal": "115.00",
    "impuestosDocSustento": [
        {
            "codImpuestoDocSustento": "2",
            "codigoPorcentaje": "4",
            "baseImponible": "100.00",
            "tarifa": "15.00",
            "valorImpuesto": "15.00",
        }
    ],
    "retenciones": [RETENTION],
    "pagos": [{"formaPago": "20", "total": "115.00"}],
}
PAYLOAD: dict[str, JsonValue] = {
    "documentType": "07",
    "externalId": "synthetic-withholding",
    "estab": "001",
    "ptoEmi": "001",
    "secuencial": "000000007",
    "fechaEmision": "10/12/2026",
    "tipoIdentificacionSujetoRetenido": "06",
    "parteRel": "NO",
    "razonSocialSujetoRetenido": "SUJETO SINTETICO",
    "identificacionSujetoRetenido": "TEST-07",
    "periodoFiscal": "12/2026",
    "docsSustento": [SUPPORT],
}


@pytest.mark.arch("§2 §2.2 §7.2")
@pytest.mark.parametrize("related", ["SI", "NO"])
def test_withholding_ats_schema_and_xades_signature(
    identity: tuple[CertificateMaterial, str], related: str
) -> None:
    number = InvoiceNumber.read(SCOPE, PAYLOAD, "07")
    access_key = number.access_key("12345678")
    renderer = SriInvoiceXml()
    unsigned = renderer.render(ISSUER, access_key, {**PAYLOAD, "parteRel": related})
    root = etree.fromstring(unsigned)
    schema = etree.XMLSchema(etree.parse(str(SCHEMAS / "ComprobanteRetencion_V2.0.0.xsd")))
    schema.assertValid(root)
    assert (
        number.series.partition.endswith("#07")
        and AccessKey.decode(access_key).document_type == "07"
    )
    assert root.findtext("infoCompRetencion/parteRel") == related
    material, _fingerprint = identity
    key, certificate, _chain = load_key_and_certificates(material.pkcs12, material.password)
    assert isinstance(key, RSAPrivateKey) and certificate is not None
    signed = SriProfileSigner(START).sign(
        root, key=key, cert=[certificate], reference_uri="#comprobante", id_attribute="id"
    )
    renderer.validate_signed(etree.tostring(signed), access_key)


@pytest.fixture
def rig(identity: tuple[CertificateMaterial, str]) -> SigningTestRig:
    fixture = SigningTestRig(identity)
    fixture.series.clock.advance(timedelta(hours=6))
    return fixture


def _object(payload: PayloadValue) -> dict[str, PayloadValue]:
    assert isinstance(payload, dict)
    return payload


def _post(
    rig: SigningTestRig, payload: dict[str, JsonValue], scope: AdmissionScope = SCOPE
) -> HttpResponse:
    service = AdmissionService(
        rig.series.objects,
        rig.series.state,
        rig.series.clock,
        MemoryFaultInjector(),
        observer=rig.series.observer,
        validate_size=InvoiceSizeGuard(rig.series.state, rig.xml).validate,
    )
    request = HttpRequest(
        "POST",
        f"/v1/issuers/{scope.issuer_id}/withholding-certificates",
        {"Idempotency-Key": "withholding-fixture"},
        json.dumps(payload),
    )
    return InvoiceHandler(service, _object).handle(scope, request)


@pytest.mark.arch("§4.1 §6 §9")
@pytest.mark.parametrize("setting", [False, 1, "true", None])
def test_withholding_is_rejected_with_403_when_profile_disables_it(
    rig: SigningTestRig, setting: bool | int | str | None
) -> None:
    if setting is not None:
        rig.patch_profile(StateChanges(assign={"withholdingEnabled": setting}))
    response = _post(rig, PAYLOAD)
    assert (response.status_code, json.loads(response.body)) == (
        403,
        {"code": "WITHHOLDING_DISABLED"},
    )
    assert rig.series.objects.list_prefix("admissions/", limit=1).objects == ()


@pytest.mark.arch("§4.1 §6.2 §7.2")
def test_withholding_replays_the_same_committed_admission(rig: SigningTestRig) -> None:
    rig.patch_profile(StateChanges(assign={"withholdingEnabled": True}))
    admitted = _post(rig, PAYLOAD)
    assert admitted.status_code == 202
    document = json.loads(admitted.body)["id"]
    assert str(rig.series.attributes(StateKey(f"DOC#{document}", "HEADER"))["seriesKey"]).endswith(
        "#07"
    )
    rig.patch_profile(StateChanges(assign={"withholdingEnabled": False}))
    replay = _post(rig, PAYLOAD)
    assert replay.status_code == 202 and replay.headers["Idempotent-Replay"] == "true"
    assert json.loads(replay.body)["id"] == document


@pytest.mark.arch("§4.1 §7.2 §7.3")
def test_withholding_claims_and_signs_through_the_shared_worker(rig: SigningTestRig) -> None:
    document = _signed_withholding(rig)
    assert AccessKey.decode(rig.access_key(document)).document_type == DocumentFamily.WITHHOLDING
    assert (
        rig.series.attributes(StateKey(f"DOC#{document}", "HEADER"))["fiscalStatus"]
        == FiscalStatus.SIGNED
    )


@pytest.mark.arch("§6 §9 P-07")
@pytest.mark.parametrize(
    "other",
    [
        replace(SCOPE, issuer_id="synthetic-other"),
        replace(SCOPE, environment=FiscalEnvironment.PRODUCTION),
    ],
)
def test_withholding_gate_is_scoped_to_issuer_and_environment(
    rig: SigningTestRig, other: AdmissionScope
) -> None:
    rig.patch_profile(StateChanges(assign={"withholdingEnabled": True}))
    assert _post(rig, PAYLOAD, other).status_code == 403
    assert _post(rig, PAYLOAD).status_code == 202


@pytest.mark.arch("§2 §4.1 §6")
@pytest.mark.parametrize(
    ("fields", "support", "status", "error"),
    [
        ({}, {"codDocSustento": "02"}, 422, "WITHHOLDING_SUPPORT_NOT_SUPPORTED"),
        ({}, {"codSustento": "10"}, 422, "WITHHOLDING_SUPPORT_NOT_SUPPORTED"),
        (
            {},
            {"retenciones": [{**RETENTION, "codigoRetencion": "338"}]},
            422,
            "WITHHOLDING_SUPPORT_NOT_SUPPORTED",
        ),
        pytest.param(
            {},
            {"retenciones": [{**RETENTION, "valorRetenido": "9.99"}]},
            400,
            "INVALID_REQUEST",
            id="incorrect-amount",
        ),
        ({}, {"reembolsos": []}, 422, "WITHHOLDING_SUPPORT_NOT_SUPPORTED"),
        ({"maquinaFiscal": {}}, {}, 422, "WITHHOLDING_SUPPORT_NOT_SUPPORTED"),
        ({}, {"pagoLocExt": "02"}, 422, "WITHHOLDING_FOREIGN_PAYMENT_NOT_SUPPORTED"),
        ({}, {"paisEfecPago": None}, 422, "WITHHOLDING_FOREIGN_PAYMENT_NOT_SUPPORTED"),
        (
            {"tipoIdentificacionSujetoRetenido": "08"},
            {},
            422,
            "WITHHOLDING_FOREIGN_PAYMENT_NOT_SUPPORTED",
        ),
        ({"parteRel": "INVALID"}, {}, 400, "INVALID_REQUEST"),
        ({"periodoFiscal": "13/2026"}, {}, 400, "INVALID_REQUEST"),
        ({}, {"fechaEmisionDocSustento": "11/12/2026"}, 400, "INVALID_REQUEST"),
        ({"fechaEmision": "11/12/2026"}, {}, 400, "INVALID_REQUEST"),
    ],
)
def test_withholding_rejects_unsupported_or_invalid_inputs(
    rig: SigningTestRig,
    fields: dict[str, JsonValue],
    support: dict[str, JsonValue],
    status: int,
    error: str,
) -> None:
    rig.patch_profile(StateChanges(assign={"withholdingEnabled": True}))
    response = _post(rig, {**PAYLOAD, **fields, "docsSustento": [{**SUPPORT, **support}]})
    assert (response.status_code, json.loads(response.body)) == (status, {"code": error})
    assert rig.series.objects.list_prefix("admissions/", limit=1).objects == ()


def _signed_withholding(rig: SigningTestRig) -> str:
    rig.patch_profile(StateChanges(assign={"withholdingEnabled": True}))
    rig.series.initializer.execute(
        replace(SERIES, document_type=DocumentFamily.WITHHOLDING), replace(CUT, sequential=6)
    )
    response = _post(rig, PAYLOAD)
    assert response.status_code == 202
    document = json.loads(response.body)["id"]
    assert isinstance(document, str)
    (initial,) = rig.series.intents(document)
    assert rig.series.start(document) == OutboxEffectOutcome.APPLIED
    _process_fiscal(rig, _intent_for(rig, document, INVOICE_OPERATION, skip=initial))
    return document


@pytest.mark.arch("§2 §4.1")
@pytest.mark.parametrize(
    "support",
    [
        {"codDocSustento": "03"},
        {
            "retenciones": [
                {
                    **RETENTION,
                    "baseImponible": "33.33",
                    "porcentajeRetener": "1.75",
                    "valorRetenido": "0.58",
                }
            ]
        },
    ],
    ids=["purchase-settlement", "rounded-amount"],
)
def test_withholding_accepts_supported_inputs(
    rig: SigningTestRig, support: dict[str, JsonValue]
) -> None:
    rig.patch_profile(StateChanges(assign={"withholdingEnabled": True}))
    accepted = _post(rig, {**PAYLOAD, "docsSustento": [{**SUPPORT, **support}]})
    assert accepted.status_code == 202


@pytest.mark.arch("§2 §4.1")
def test_withholding_accepts_the_continental_date_after_midnight(rig: SigningTestRig) -> None:
    rig.patch_profile(StateChanges(assign={"withholdingEnabled": True}))
    midnight_window = START + timedelta(days=1, hours=5, minutes=30)
    rig.series.clock.advance(midnight_window - rig.series.clock.now())
    future = _post(rig, {**PAYLOAD, "fechaEmision": "12/12/2026"})
    assert (future.status_code, json.loads(future.body)) == (400, {"code": "INVALID_REQUEST"})
    assert _post(rig, {**PAYLOAD, "fechaEmision": "11/12/2026"}).status_code == 202


@pytest.mark.arch("§4.1 §6.2")
def test_withholding_correction_is_not_enabled(rig: SigningTestRig) -> None:
    _receiver(rig, SriReception(ReceptionStatus.RETURNED, ("35",)))
    document = _signed_withholding(rig)
    dispatch = next(
        key
        for key in rig.series.intents(document)
        if rig.series.attributes(key)["state"] == IntentStatus.PENDING
        and rig.series.attributes(key)["operation"] == INVOICE_OPERATION
    )
    rig.series.clock.advance(timedelta(seconds=2))
    _process_fiscal(rig, dispatch)
    assert (
        rig.series.attributes(StateKey(f"DOC#{document}", "HEADER"))["fiscalStatus"]
        == FiscalStatus.RETURNED
    )
    rig.patch_profile(StateChanges(assign={"correctionEnabled": True}))
    admissions = rig.series.objects.list_prefix("admissions/", limit=20).objects
    assert admissions
    rejected = _submit_correction(rig, document, "correct-withholding", PAYLOAD)
    assert (rejected.status_code, json.loads(rejected.body)) == (
        422,
        {"code": "CORRECTION_NOT_ENABLED"},
    )
    assert rig.series.objects.list_prefix("admissions/", limit=20).objects == admissions
