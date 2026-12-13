from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
import xmlsec
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from signxml.algorithms import CanonicalizationMethod, DigestAlgorithm

from tools.xades_spike.certification_invoice import CertificationInvoice
from tools.xades_spike.invoice import DS, certification_key, parse_xml
from tools.xades_spike.signing import sign_python
from tools.xades_spike.sri import authorize, receive
from tools.xades_spike.sri_outcome import SriOutcome
from tools.xades_spike.verification import RSA_SHA1, XADES, verify_signature

EXAMPLE = Path(__file__).parents[2] / "tools/xades_spike/invoice.xml"


@pytest.mark.arch("§2.2")
def test_prepare_builds_certification_invoice_with_valid_access_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "tools.xades_spike.certification_invoice.randbelow", lambda _limit: 12_345_678
    )
    invoice = CertificationInvoice(
        ruc="0000000000001",
        business_name="EMISOR SINTETICO",
        address="DIRECCION SINTETICA",
        rimpe="entrepreneur",
        accounting_required=True,
    ).to_xml(date(2026, 2, 3))

    key = certification_key(invoice)
    assert len(key) == 49
    assert key == "0302202601000000000000110010010123456791234567815"
    root = parse_xml(invoice)
    assert root.findtext("infoTributaria/ambiente") == "1"
    assert root.findtext("infoTributaria/contribuyenteRimpe") == "CONTRIBUYENTE RÉGIMEN RIMPE"
    assert root.findtext("infoFactura/obligadoContabilidad") == "SI"
    tax = "infoFactura/totalConImpuestos/totalImpuesto"
    assert root.findtext(f"{tax}/codigoPorcentaje") == "4"
    assert root.findtext(f"{tax}/baseImponible") == "1.00"
    assert root.findtext(f"{tax}/valor") == "0.15"
    assert root.findtext("infoFactura/importeTotal") == "1.15"
    assert root.findtext("infoFactura/pagos/pago/total") == "1.15"
    assert [element.tag for element in root.findall("detalles/detalle/impuestos/impuesto/*")] == [
        "codigo",
        "codigoPorcentaje",
        "tarifa",
        "baseImponible",
        "valor",
    ]


@pytest.mark.arch("§2.2")
@pytest.mark.parametrize(
    ("original", "replacement", "expected_error"),
    [
        (b"<ambiente>1", b"<ambiente>2", "certification"),
        (b"<secuencial>000000001", b"<secuencial>000000002", "access key"),
    ],
)
def test_certification_key_rejects_production_or_mismatched_invoice(
    original: bytes, replacement: bytes, expected_error: str
) -> None:
    with pytest.raises(ValueError, match=expected_error):
        certification_key(EXAMPLE.read_bytes().replace(original, replacement))


@pytest.mark.arch("§2.2")
@pytest.mark.parametrize("outcome", [SriOutcome("RECIBIDA", ()), SriOutcome("DEVUELTA", ("39",))])
def test_receive_posts_final_bytes_only_to_certification(outcome: SriOutcome) -> None:
    signed_bytes = b"signed invoice bytes"
    messages = """<comprobantes><comprobante><mensajes>
        <mensaje><identificador>39</identificador><mensaje>FIRMA INVALIDA</mensaje></mensaje>
        <mensaje><identificador>0000000000001</identificador></mensaje>
        <mensaje><identificador>TEXTO</identificador></mensaje>
    </mensajes></comprobante></comprobantes>"""

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "celcer.sri.gob.ec"
        assert b"c2lnbmVkIGludm9pY2UgYnl0ZXM=" in request.content
        return httpx.Response(
            200,
            content=f"""<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">
            <s:Body><r:validarComprobanteResponse xmlns:r="http://ec.gob.sri.ws.recepcion">
            <RespuestaRecepcionComprobante><estado>{outcome.status}</estado>
            {messages if outcome.codes else ""}
            </RespuestaRecepcionComprobante></r:validarComprobanteResponse></s:Body>
            </s:Envelope>""",
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert receive(client, signed_bytes) == outcome


@pytest.mark.arch("§2.2")
@pytest.mark.parametrize(
    ("matches", "outcome"),
    [
        (True, SriOutcome("AUTORIZADO", ())),
        (True, SriOutcome("NO AUTORIZADO", ("39",))),
        (False, SriOutcome("AUTORIZADO", ())),
    ],
)
def test_authorize_requires_response_for_the_requested_key(
    matches: bool, outcome: SriOutcome
) -> None:
    key = certification_key(EXAMPLE.read_bytes())
    echoed_key = key if matches else "0" * len(key)
    messages = (
        "<mensajes><mensaje><identificador>39</identificador></mensaje></mensajes>"
        if outcome.codes
        else ""
    )
    reply = f"""<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">
    <s:Body><a:autorizacionComprobanteResponse xmlns:a="http://ec.gob.sri.ws.autorizacion">
    <RespuestaAutorizacionComprobante><claveAccesoConsultada>{echoed_key}</claveAccesoConsultada>
    <autorizaciones><autorizacion><estado>{outcome.status}</estado>
    {messages}</autorizacion></autorizaciones>
    </RespuestaAutorizacionComprobante></a:autorizacionComprobanteResponse></s:Body>
    </s:Envelope>"""
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=reply))
    with httpx.Client(transport=transport) as client:
        if matches:
            assert authorize(client, key) == outcome
        else:
            with pytest.raises(ValueError, match="authorization response"):
                authorize(client, key)


@pytest.fixture(scope="module")
def signing_identity() -> tuple[RSAPrivateKey, x509.Certificate]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name(
        [
            x509.NameAttribute(x509.NameOID.COMMON_NAME, "Synthetic XAdES test"),
            x509.NameAttribute(x509.NameOID.LOCALITY_NAME, "Quito"),
        ]
    )
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(datetime(2020, 1, 1, tzinfo=UTC))
        .not_valid_after(datetime(2040, 1, 1, tzinfo=UTC))
        .sign(key, hashes.SHA256())
    )
    return key, certificate


@pytest.mark.arch("§2.2")
def test_independent_verifier_rejects_changed_invoice(
    signing_identity: tuple[RSAPrivateKey, x509.Certificate],
) -> None:
    private_key, certificate = signing_identity
    signed = sign_python(EXAMPLE.read_bytes(), private_key, certificate)
    assert verify_signature(signed, certificate) == RSA_SHA1
    with pytest.raises(xmlsec.VerificationError):
        verify_signature(signed.replace(b"CONCEPTO SINTETICO", b"CONCEPTO ALTERADO"), certificate)


@pytest.mark.arch("§2.2")
def test_python_candidate_emits_sri_signing_certificate(
    signing_identity: tuple[RSAPrivateKey, x509.Certificate],
) -> None:
    private_key, certificate = signing_identity
    root = parse_xml(sign_python(EXAMPLE.read_bytes(), private_key, certificate))
    properties = root.find(f".//{XADES}SignedSignatureProperties")
    assert properties is not None
    certificate_path = f"{XADES}SigningCertificate/{XADES}Cert"
    assert (
        properties.findtext(f"{certificate_path}/{XADES}IssuerSerial/{DS}X509IssuerName")
        == certificate.issuer.rfc4514_string()
    )
    assert properties.find(f"{XADES}SigningCertificateV2") is None
    canonicalization = root.find(f".//{DS}SignedInfo/{DS}CanonicalizationMethod")
    assert canonicalization is not None
    assert canonicalization.get("Algorithm") == CanonicalizationMethod.CANONICAL_XML_1_0.value
    methods = root.findall(f".//{DS}DigestMethod")
    assert {method.get("Algorithm") for method in methods} == {DigestAlgorithm.SHA1.value}
