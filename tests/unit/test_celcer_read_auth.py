from unittest.mock import Mock
from urllib.parse import parse_qs

import httpx
import pytest

from invoicing.handlers.m2m_route import READ
from tools.celcer_read_auth import CelcerReadAuth

pytestmark = pytest.mark.arch("§9")
API = "https://fixture.execute-api.us-east-1.amazonaws.com"
ACCOUNT = "111111111111"
BATCH = "/v1/batches/fixture"


def _auth(clock: Mock) -> CelcerReadAuth:
    return CelcerReadAuth(API, ACCOUNT, httpx.BasicAuth("fixture", "synthetic"), clock)


def _token(request: httpx.Request) -> httpx.Response:
    assert (
        request.url.host
        == f"invoicing-dev-celcer-{ACCOUNT}-us-east-1.auth.us-east-1.amazoncognito.com"
    )
    assert request.extensions["timeout"] == httpx.Timeout(15, connect=3).as_dict()
    assert request.headers["Authorization"].startswith("Basic ")
    assert parse_qs(request.content.decode()) == {
        "grant_type": ["client_credentials"],
        "scope": [READ],
    }
    return httpx.Response(
        200, json={"access_token": "fixture", "expires_in": 100, "token_type": "Bearer"}
    )


def test_celcer_reads_reuse_token_until_refresh_window() -> None:
    clock = Mock(return_value=0)
    grant = Mock()

    def serve(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            grant()
            return _token(request)
        assert request.headers["Authorization"] == "Bearer fixture"
        return httpx.Response(200)

    with httpx.Client(
        base_url=API, auth=_auth(clock), transport=httpx.MockTransport(serve)
    ) as client:
        client.get(BATCH)
        clock.return_value = 74
        client.get(f"{BATCH}/items")
        assert grant.call_count == 1
        clock.return_value = 75
        client.get(BATCH)
        assert grant.call_count == 2


def test_celcer_unauthorized_read_retries_only_once() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        return _token(request) if request.method == "POST" else httpx.Response(401)

    handler = Mock(side_effect=serve)
    with httpx.Client(
        base_url=API, auth=_auth(Mock(return_value=0)), transport=httpx.MockTransport(handler)
    ) as client:
        assert client.get(BATCH).status_code == 401
    assert [call.args[0].method for call in handler.call_args_list] == [
        "POST",
        "GET",
        "POST",
        "GET",
    ]


@pytest.mark.parametrize(
    ("method", "url"), [("GET", "https://other.invalid" + BATCH), ("POST", API + BATCH)]
)
def test_celcer_wrong_destination_or_write_never_requests_token(method: str, url: str) -> None:
    transport = Mock()
    with (
        httpx.Client(auth=_auth(Mock()), transport=httpx.MockTransport(transport)) as client,
        pytest.raises(ValueError, match="Celcer read"),
    ):
        client.request(method, url)
    transport.assert_not_called()
