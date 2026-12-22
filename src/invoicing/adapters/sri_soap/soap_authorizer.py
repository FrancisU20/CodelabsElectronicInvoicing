from collections.abc import Callable

import httpx
from lxml import etree

from invoicing.adapters.sri_soap.authorization_classifier import AUTHORIZATION
from invoicing.adapters.sri_soap.dev_dispatcher_auth import DevDispatcherAuth
from invoicing.adapters.sri_soap.soap_protocol import (
    LIMITS,
    SOAP,
    SRI_HOSTS,
    TIMEOUT,
    request_failure,
)
from invoicing.ports.services.environment_mismatch import EnvironmentMismatch
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

AUTHORIZATION_PATH = "/comprobantes-electronicos-ws/AutorizacionComprobantesOffline"


class SoapAuthorizer:
    def __init__(
        self,
        environment: FiscalEnvironment,
        endpoint: str,
        *,
        auth: httpx.Auth | None = None,
        client: Callable[..., httpx.Client] = httpx.Client,
    ) -> None:
        _check_destination(environment, endpoint, auth)
        self._environment = environment
        self._endpoint = endpoint
        self._auth = auth
        self._client = client

    def authorize(self, environment: FiscalEnvironment, access_key: str) -> bytes | None:
        if environment != self._environment:
            raise EnvironmentMismatch(
                "SRI authorization destination does not match the environment"
            )
        envelope = etree.Element(f"{SOAP}Envelope")
        body = etree.SubElement(envelope, f"{SOAP}Body")
        operation = etree.SubElement(body, AUTHORIZATION)
        etree.SubElement(operation, "claveAccesoComprobante").text = access_key
        try:
            with self._client(
                timeout=TIMEOUT,
                limits=LIMITS,
                auth=self._auth,
                trust_env=False,
                follow_redirects=False,
            ) as client:
                response = client.post(
                    self._endpoint,
                    content=etree.tostring(envelope),
                    headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": '""'},
                )
        except (httpx.DecodingError, httpx.PoolTimeout):
            return b""
        except httpx.TransportError:
            return None
        if request_failure(response):
            return b""
        return response.content if response.is_success else None


def _check_destination(
    environment: FiscalEnvironment, endpoint: str, auth: httpx.Auth | None
) -> None:
    url = httpx.URL(endpoint)
    dev = type(auth) is DevDispatcherAuth
    if (
        (dev and environment != FiscalEnvironment.CERTIFICATION)
        or (auth is not None and not dev)
        or url.scheme != "https"
        or url.port is not None
        or url.path != AUTHORIZATION_PATH
        or url.userinfo
        or url.query
        or url.fragment
        or (not dev and url.host != SRI_HOSTS[environment])
    ):
        raise EnvironmentMismatch("Invalid SRI authorization destination")
