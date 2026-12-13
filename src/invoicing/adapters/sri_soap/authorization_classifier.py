from lxml import etree

from invoicing.adapters.signing.xml_parser import parse_invoice
from invoicing.adapters.sri_soap.authorization_entry import AuthorizationEntry
from invoicing.adapters.sri_soap.soap_protocol import SOAP, one_child, scalar
from invoicing.application.authorization.authorization_settings import AUTHORIZE_OPERATION
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.services.authorization_decision import AuthorizationDecision
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

AUTHORIZATION = "{http://ec.gob.sri.ws.autorizacion}" + AUTHORIZE_OPERATION
SIGNATURE_NS = "{http://www.w3.org/2000/09/xmldsig#}"
AUTHORIZED = "AUTORIZADO"
NOT_AUTHORIZED = "NO AUTORIZADO"
IN_PROGRESS = "EN PROCESO"
STATES = frozenset({AUTHORIZED, NOT_AUTHORIZED, IN_PROGRESS})
ENTRY = "autorizacion"


class AuthorizationClassifier:
    def classify(
        self,
        environment: FiscalEnvironment,
        access_key: str,
        signed: bytes,
        response: bytes | None,
    ) -> AuthorizationDecision:
        if response is None:
            return AuthorizationDecision()
        try:
            return _decide(environment, access_key, signed, _entries(response, access_key))
        except (ValueError, etree.LxmlError):
            return AuthorizationDecision(unclassified=True)

    def classify_evidence(
        self, environment: FiscalEnvironment, access_key: str, signed: bytes, evidence: bytes
    ) -> AuthorizationDecision:
        try:
            entry = parse_invoice(evidence)
            if entry.tag != ENTRY:
                raise ValueError("Invalid authorization evidence")
            return _decide(environment, access_key, signed, (entry,))
        except (ValueError, etree.LxmlError):
            return AuthorizationDecision(unclassified=True)


def _entries(response: bytes, access_key: str) -> tuple[etree._Element, ...]:
    root = parse_invoice(response)
    if root.tag != f"{SOAP}Envelope":
        raise ValueError("Invalid authorization envelope")
    body = one_child(root, f"{SOAP}Body")
    operation = one_child(body, f"{AUTHORIZATION}Response")
    receipt = one_child(operation, "RespuestaAutorizacionComprobante")
    if len(body) != 1 or len(operation) != 1:
        raise ValueError("Ambiguous authorization envelope")
    if scalar(receipt, "claveAccesoConsultada") != access_key:
        raise ValueError("Authorization response key does not match")
    count = scalar(receipt, "numeroComprobantes")
    containers = receipt.findall("autorizaciones")
    if not containers and count == "0":
        return ()
    group = one_child(receipt, "autorizaciones")
    entries = tuple(group.findall(ENTRY))
    if len(group) != len(entries) or count != str(len(entries)):
        raise ValueError("Authorization response count does not match")
    return entries


def _signature(signed: etree._Element, access_key: str) -> str:
    if scalar(one_child(signed, "infoTributaria"), "claveAcceso") != access_key:
        raise ValueError("Signed invoice access key does not match")
    signature = scalar(
        one_child(signed, f"{SIGNATURE_NS}Signature"), f"{SIGNATURE_NS}SignatureValue"
    )
    if not signature:
        raise ValueError("Empty signature value")
    return signature


def _match(
    entry: etree._Element, environment: FiscalEnvironment, access_key: str, signature: str
) -> AuthorizationEntry | None:
    if environment != FiscalEnvironment.CERTIFICATION or scalar(entry, "ambiente") != "PRUEBAS":
        raise ValueError("Unverified fiscal environment in authorization")
    invoice = parse_invoice(scalar(entry, "comprobante").encode())
    if _signature(invoice, access_key) != signature:
        return None
    status = scalar(entry, "estado")
    if status not in STATES:
        raise ValueError("Unknown authorization status")
    number = _optional_scalar(entry, "numeroAutorizacion")
    if status == AUTHORIZED and not number:
        raise ValueError("Missing authorization number")
    return AuthorizationEntry(entry, status, number, _optional_scalar(entry, "fechaAutorizacion"))


def _optional_scalar(entry: etree._Element, name: str) -> str | None:
    return scalar(entry, name) or None if entry.find(name) is not None else None


def _decide(
    environment: FiscalEnvironment,
    access_key: str,
    signed: bytes,
    entries: tuple[etree._Element, ...],
) -> AuthorizationDecision:
    if not entries:
        return AuthorizationDecision()
    signature = _signature(parse_invoice(signed), access_key)
    matching = tuple(
        match
        for entry in entries
        if (match := _match(entry, environment, access_key, signature)) is not None
    )
    ignored = len(entries) - len(matching)
    accepted = tuple(entry for entry in matching if entry.status == AUTHORIZED)
    if len({entry.number for entry in accepted}) > 1:
        return AuthorizationDecision(ignored=ignored, unclassified=True)
    if accepted:
        return _decision(FiscalStatus.AUTHORIZED, accepted[0], ignored)
    rejected = next((entry for entry in matching if entry.status == NOT_AUTHORIZED), None)
    if rejected is not None and not any(entry.status == IN_PROGRESS for entry in matching):
        return _decision(FiscalStatus.NOT_AUTHORIZED, rejected, ignored)
    return AuthorizationDecision(ignored=ignored)


def _decision(
    status: FiscalStatus, entry: AuthorizationEntry, ignored: int
) -> AuthorizationDecision:
    return AuthorizationDecision(
        status,
        etree.tostring(entry.element, with_tail=False),
        entry.number,
        entry.timestamp,
        ignored,
        rejection_codes=tuple(
            code
            for detail in entry.element.findall("mensajes/mensaje")
            if (code := _optional_scalar(detail, "identificador")) is not None
        )
        if status == FiscalStatus.NOT_AUTHORIZED
        else (),
    )
