from functools import partial
from unittest.mock import MagicMock, Mock

import httpx
import pytest

from invoicing.adapters.sri_soap.dev_dispatcher_auth import DevDispatcherAuth
from invoicing.adapters.sri_soap.soap_authorizer import AUTHORIZATION_PATH, SoapAuthorizer
from invoicing.adapters.sri_soap.soap_protocol import LIMITS, TIMEOUT
from invoicing.ports.services.environment_mismatch import EnvironmentMismatch
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

CERTIFICATION = FiscalEnvironment.CERTIFICATION
ENDPOINT = f"https://celcer.sri.gob.ec{AUTHORIZATION_PATH}"


@pytest.mark.arch("§8")
def test_authorizer_opens_an_isolated_connection_per_call() -> None:
    first, second = MagicMock(), MagicMock()
    first.__enter__.return_value.post.return_value = httpx.Response(200, content=b"first")
    second.__enter__.return_value.post.return_value = httpx.Response(200, content=b"second")
    clients = Mock(side_effect=[first, second])
    authorizer = SoapAuthorizer(CERTIFICATION, ENDPOINT, client=clients)
    assert authorizer.authorize(CERTIFICATION, "test-key") == b"first"
    assert authorizer.authorize(CERTIFICATION, "test-key") == b"second"
    assert clients.call_count == 2
    assert all(
        call.kwargs
        == {
            "timeout": TIMEOUT,
            "limits": LIMITS,
            "auth": None,
            "trust_env": False,
            "follow_redirects": False,
        }
        for call in clients.call_args_list
    )
    request = first.__enter__.return_value.post.call_args
    assert request.args == (ENDPOINT,)
    assert b"<claveAccesoComprobante>test-key</claveAccesoComprobante>" in request.kwargs["content"]
    first.__exit__.assert_called_once()
    second.__exit__.assert_called_once()


@pytest.mark.arch("§1.1")
@pytest.mark.parametrize(
    "endpoint",
    [
        ENDPOINT.replace("https:", "http:"),
        ENDPOINT.replace("celcer", "cel"),
        ENDPOINT + "?redirect=1",
        ENDPOINT.replace("celcer", "user@celcer"),
    ],
)
def test_authorizer_rejects_an_unbound_destination(endpoint: str) -> None:
    with pytest.raises(EnvironmentMismatch):
        SoapAuthorizer(CERTIFICATION, endpoint)


@pytest.mark.arch("§1.1")
def test_production_authorizer_uses_only_the_production_host() -> None:
    client = MagicMock()
    connection = client.return_value.__enter__.return_value
    connection.post.return_value = httpx.Response(200, content=b"reply")
    endpoint = ENDPOINT.replace("celcer", "cel")
    authorizer = SoapAuthorizer(FiscalEnvironment.PRODUCTION, endpoint, client=client)
    assert authorizer.authorize(FiscalEnvironment.PRODUCTION, "test-key") == b"reply"
    assert connection.post.call_args.args == (endpoint,)
    with pytest.raises(EnvironmentMismatch):
        SoapAuthorizer(FiscalEnvironment.PRODUCTION, ENDPOINT)
    with pytest.raises(EnvironmentMismatch):
        SoapAuthorizer(FiscalEnvironment.PRODUCTION, endpoint, auth=Mock(spec=DevDispatcherAuth))


@pytest.mark.arch("§1.1")
def test_authorizer_rejects_other_environment_before_connecting() -> None:
    client = Mock()
    authorizer = SoapAuthorizer(CERTIFICATION, ENDPOINT, client=client)
    with pytest.raises(EnvironmentMismatch):
        authorizer.authorize(FiscalEnvironment.PRODUCTION, "test-key")
    client.assert_not_called()


@pytest.mark.arch("§5.1")
@pytest.mark.parametrize(
    "result",
    [
        httpx.ConnectError("connection refused"),
        httpx.ReadTimeout("no reply"),
        httpx.Response(302, headers={"Location": "https://example.test"}),
        httpx.Response(503),
    ],
)
def test_authorization_transport_failure_has_no_result(
    result: httpx.TransportError | httpx.Response,
) -> None:
    client = MagicMock()
    post = client.return_value.__enter__.return_value.post
    if isinstance(result, httpx.TransportError):
        post.side_effect = result
    else:
        post.return_value = result
    assert (
        SoapAuthorizer(CERTIFICATION, ENDPOINT, client=client).authorize(CERTIFICATION, "test-key")
        is None
    )


@pytest.mark.arch("§5.1")
def test_authorizer_exposes_undecodable_http_body_as_invalid_soap() -> None:
    def malformed(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Content-Encoding": "gzip"}, content=b"invalid gzip")

    client = partial(httpx.Client, transport=httpx.MockTransport(malformed))
    authorizer = SoapAuthorizer(CERTIFICATION, ENDPOINT, client=client)
    assert authorizer.authorize(CERTIFICATION, "test-key") == b""


@pytest.mark.arch("§8")
@pytest.mark.parametrize(("status", "expected"), [(400, b""), (429, None), (408, None)])
def test_authorization_separates_request_errors_from_unavailability(
    status: int, expected: bytes | None
) -> None:
    client = MagicMock()
    client.return_value.__enter__.return_value.post.return_value = httpx.Response(status)
    authorizer = SoapAuthorizer(CERTIFICATION, ENDPOINT, client=client)
    assert authorizer.authorize(CERTIFICATION, "test-key") == expected
