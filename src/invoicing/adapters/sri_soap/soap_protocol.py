import httpx
from lxml import etree

from invoicing.ports.services.fiscal_environment import FiscalEnvironment

SOAP = "{http://schemas.xmlsoap.org/soap/envelope/}"
SRI_HOSTS = {
    FiscalEnvironment.CERTIFICATION: "celcer.sri.gob.ec",
    FiscalEnvironment.PRODUCTION: "cel.sri.gob.ec",
}
SRI_ENVIRONMENT_NAMES = {
    FiscalEnvironment.CERTIFICATION: "PRUEBAS",
    FiscalEnvironment.PRODUCTION: "PRODUCCIÓN",
}
TIMEOUT = httpx.Timeout(20, connect=3)
LIMITS = httpx.Limits(max_keepalive_connections=0)


def one_child(parent: etree._Element, tag: str) -> etree._Element:
    children = parent.findall(tag)
    if len(children) != 1:
        raise ValueError("Expected one SOAP response field")
    return children[0]


def scalar(parent: etree._Element, tag: str) -> str:
    element = one_child(parent, tag)
    if len(element) or element.text is None:
        raise ValueError("Invalid SOAP scalar")
    return element.text.strip()


def request_failure(reply: httpx.Response) -> bool:
    return reply.is_client_error and reply.status_code not in {
        httpx.codes.REQUEST_TIMEOUT,
        httpx.codes.TOO_MANY_REQUESTS,
    }
