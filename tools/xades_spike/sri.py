from base64 import b64encode

import httpx
from lxml import etree

from tools.xades_spike.invoice import parse_xml

CERTIFICATION_URL = "https://celcer.sri.gob.ec/comprobantes-electronicos-ws"
SOAP = "{http://schemas.xmlsoap.org/soap/envelope/}"
RECEPTION = "{http://ec.gob.sri.ws.recepcion}"
AUTHORIZATION = "{http://ec.gob.sri.ws.autorizacion}"


def receive(client: httpx.Client, signed_bytes: bytes) -> str:
    receipts = _request(
        client,
        "RecepcionComprobantesOffline",
        RECEPTION + "validarComprobante",
        ("xml", b64encode(signed_bytes).decode("ascii")),
    )
    status = receipts.findtext("RespuestaRecepcionComprobante/estado")
    if status not in {"RECIBIDA", "DEVUELTA"}:
        raise ValueError("Unexpected certification reception status")
    return status


def authorize(client: httpx.Client, access_key: str) -> str:
    authorizations = _request(
        client,
        "AutorizacionComprobantesOffline",
        AUTHORIZATION + "autorizacionComprobante",
        ("claveAccesoComprobante", access_key),
    ).find("RespuestaAutorizacionComprobante")
    if authorizations is None or authorizations.findtext("claveAccesoConsultada") != access_key:
        raise ValueError("Unexpected certification authorization response")
    statuses = {
        entry.findtext("estado") for entry in authorizations.findall("autorizaciones/autorizacion")
    }
    if not statuses <= {"AUTORIZADO", "NO AUTORIZADO"}:
        raise ValueError("Unexpected certification authorization status")
    if "AUTORIZADO" in statuses:
        return "AUTORIZADO"
    return "NO AUTORIZADO" if statuses else "PENDIENTE"


def _request(
    client: httpx.Client, service: str, operation: str, payload: tuple[str, str]
) -> etree._Element:
    envelope = etree.Element(SOAP + "Envelope")
    body = etree.SubElement(envelope, SOAP + "Body")
    query = etree.SubElement(body, operation)
    field, value = payload
    etree.SubElement(query, field).text = value
    reply = client.post(
        f"{CERTIFICATION_URL}/{service}",
        content=etree.tostring(envelope, encoding="UTF-8"),
        headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": '""'},
        follow_redirects=False,
    )
    reply.raise_for_status()
    soap_response = parse_xml(reply.content).find(f"{SOAP}Body/{operation}Response")
    if soap_response is None:
        raise ValueError("Unexpected certification SOAP response")
    return soap_response
