import pytest
from lxml import etree

from invoicing.adapters.sri_soap.authorization_classifier import AuthorizationClassifier
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from tests.fakes.authorized_document import entry as _entry
from tests.fakes.authorized_document import soap as _soap

KEY = "test-access-key"
SIGNED = b"""<factura xmlns:ds="http://www.w3.org/2000/09/xmldsig#">
<infoTributaria><claveAcceso>test-access-key</claveAcceso></infoTributaria>
<ds:Signature><ds:SignatureValue>current</ds:SignatureValue></ds:Signature></factura>"""
PREVIOUS = SIGNED.replace(b"current", b"previous")


@pytest.mark.arch("§7.3")
@pytest.mark.parametrize(
    ("response", "status", "unclassified", "ignored"),
    [
        (_soap("wrong-key"), None, True, 0),
        (_soap(KEY).replace(b">0<", b">1<"), None, True, 0),
        (_soap(KEY, _entry(b"")), None, True, 0),
        (_soap(KEY, _entry(PREVIOUS)), None, False, 1),
        (_soap(KEY, _entry(SIGNED), _entry(SIGNED)), FiscalStatus.AUTHORIZED, False, 0),
        (_soap(KEY, _entry(SIGNED), _entry(SIGNED, number="different")), None, True, 0),
        (_soap(KEY, _entry(SIGNED, "NO AUTORIZADO")), FiscalStatus.NOT_AUTHORIZED, False, 0),
        (_soap(KEY, _entry(SIGNED, "NO AUTORIZADO"), _entry(SIGNED, "EN PROCESO")), None, False, 0),
        (_soap(KEY), None, False, 0),
        (None, None, False, 0),
        (_soap(KEY, _entry(SIGNED, "UNKNOWN")), None, True, 0),
        (_soap(KEY, _entry(SIGNED)).replace(b"PRUEBAS", b"OTRO"), None, True, 0),
        (_soap(KEY, _entry(SIGNED.replace(b"test-access-key", b"other-key"))), None, True, 0),
        (
            _soap(KEY, _entry(PREVIOUS, "NO AUTORIZADO"), _entry(SIGNED)),
            FiscalStatus.AUTHORIZED,
            False,
            1,
        ),
    ],
)
def test_authorization_is_classified_for_the_signed_revision(
    response: bytes | None, status: FiscalStatus | None, unclassified: bool, ignored: int
) -> None:
    decision = AuthorizationClassifier().classify(
        FiscalEnvironment.CERTIFICATION, KEY, SIGNED, response
    )
    assert (decision.status, decision.unclassified, decision.ignored) == (
        status,
        unclassified,
        ignored,
    )


@pytest.mark.arch("§7.3")
@pytest.mark.parametrize(
    ("name", "status"), [("PRODUCCIÓN", FiscalStatus.AUTHORIZED), ("PRUEBAS", None)]
)
def test_production_authorization_requires_the_production_label(
    name: str, status: FiscalStatus | None
) -> None:
    response = _soap(KEY, _entry(SIGNED)).replace(b"PRUEBAS", name.encode())
    decision = AuthorizationClassifier().classify(
        FiscalEnvironment.PRODUCTION, KEY, SIGNED, response
    )
    assert (decision.status, decision.unclassified) == (status, status is None)


def _with_fault(response: bytes) -> bytes:
    envelope = etree.fromstring(response)
    etree.SubElement(envelope[0], "{http://schemas.xmlsoap.org/soap/envelope/}Fault")
    return etree.tostring(envelope)


@pytest.mark.arch("§7.3")
@pytest.mark.parametrize(
    "response",
    [
        _soap(KEY, _entry(SIGNED)).replace(
            b"<numeroAutorizacion>auth-test</numeroAutorizacion>", b""
        ),
        _with_fault(_soap(KEY, _entry(SIGNED))),
    ],
)
def test_incomplete_or_ambiguous_authorization_is_unclassified(response: bytes) -> None:
    decision = AuthorizationClassifier().classify(
        FiscalEnvironment.CERTIFICATION, KEY, SIGNED, response
    )

    assert (decision.status, decision.unclassified) == (None, True)
