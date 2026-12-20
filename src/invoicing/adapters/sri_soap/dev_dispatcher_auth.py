from collections.abc import Generator
from re import escape, fullmatch

import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials, RefreshableCredentials


class DevDispatcherAuth(httpx.Auth):
    requires_request_body = True

    def __init__(
        self, destination: str, region: str, credentials: Credentials | RefreshableCredentials
    ) -> None:
        self._host = self.require_host(destination, region)
        self._region = region
        self._credentials = credentials

    @staticmethod
    def require_host(destination: str, region: str) -> str:
        url = httpx.URL(destination)
        host_pattern = rf"[a-z0-9]+\.lambda-url\.{escape(region)}\.on\.aws"
        if (
            url.scheme != "https"
            or url.port is not None
            or url.userinfo
            or url.query
            or url.fragment
            or url.path != "/"
            or not fullmatch(host_pattern, url.host)
        ):
            raise ValueError("Dev SOAP destination must be the configured Lambda URL")
        return url.host

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        if (
            request.url.host != self._host
            or request.url.scheme != "https"
            or request.url.port is not None
            or request.headers.get("host") != self._host
        ):
            raise ValueError("SOAP request does not match the fixed dev destination")
        signed = AWSRequest(
            method=request.method,
            url=str(request.url),
            data=request.content,
            headers=dict(request.headers),
        )
        SigV4Auth(self._credentials.get_frozen_credentials(), "lambda", self._region).add_auth(
            signed
        )
        request.headers.update(dict(signed.headers.items()))
        yield request
