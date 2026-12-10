from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import xmlsec
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa

from tools.xades_spike.invoice import certification_key
from tools.xades_spike.signing import sign_python
from tools.xades_spike.sri import authorize, receive
from tools.xades_spike.verification import verify_signature

EXAMPLE = Path(__file__).parents[2] / "tools/xades_spike/invoice.xml"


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
def test_receive_posts_final_bytes_only_to_certification() -> None:
    signed_bytes = b"signed invoice bytes"

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "celcer.sri.gob.ec"
        assert b"c2lnbmVkIGludm9pY2UgYnl0ZXM=" in request.content
        return httpx.Response(
            200,
            content=b"""<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">
            <s:Body><r:validarComprobanteResponse xmlns:r="http://ec.gob.sri.ws.recepcion">
            <RespuestaRecepcionComprobante><estado>RECIBIDA</estado>
            </RespuestaRecepcionComprobante></r:validarComprobanteResponse></s:Body>
            </s:Envelope>""",
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert receive(client, signed_bytes) == "RECIBIDA"


@pytest.mark.arch("§2.2")
@pytest.mark.parametrize("matches", [True, False])
def test_authorize_requires_response_for_the_requested_key(matches: bool) -> None:
    key = certification_key(EXAMPLE.read_bytes())
    echoed_key = key if matches else "0" * len(key)
    reply = f"""<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">
    <s:Body><a:autorizacionComprobanteResponse xmlns:a="http://ec.gob.sri.ws.autorizacion">
    <RespuestaAutorizacionComprobante><claveAccesoConsultada>{echoed_key}</claveAccesoConsultada>
    <autorizaciones><autorizacion><estado>AUTORIZADO</estado></autorizacion></autorizaciones>
    </RespuestaAutorizacionComprobante></a:autorizacionComprobanteResponse></s:Body>
    </s:Envelope>"""
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=reply))
    with httpx.Client(transport=transport) as client:
        if matches:
            assert authorize(client, key) == "AUTORIZADO"
        else:
            with pytest.raises(ValueError, match="authorization response"):
                authorize(client, key)


@pytest.mark.arch("§2.2")
def test_independent_verifier_rejects_changed_invoice() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Synthetic XAdES test")])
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
    signed = sign_python(EXAMPLE.read_bytes(), key, certificate)
    assert verify_signature(signed, certificate).endswith("#rsa-sha256")
    with pytest.raises(xmlsec.VerificationError):
        verify_signature(signed.replace(b"CONCEPTO SINTETICO", b"CONCEPTO ALTERADO"), certificate)
