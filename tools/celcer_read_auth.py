from collections.abc import Callable, Generator
from re import fullmatch
from threading import Lock
from time import monotonic

import httpx

from invoicing.composition.dev_celcer import PREFIX
from invoicing.handlers.m2m_route import READ, M2mRoute

REFRESH_FRACTION = 0.75
TOKEN_TIMEOUT = httpx.Timeout(15, connect=3)


class CelcerReadAuth(httpx.Auth):
    def __init__(
        self,
        api: str,
        account: str,
        credentials: httpx.BasicAuth,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if not fullmatch(r"https://[a-z0-9]+\.execute-api\.us-east-1\.amazonaws\.com/?", api):
            raise ValueError("Invalid Celcer API origin")
        if not fullmatch(r"[0-9]{12}", account):
            raise ValueError("Invalid dev account")
        self._host = httpx.URL(api).host
        self._endpoint = (
            f"https://{PREFIX}{account}-us-east-1.auth.us-east-1.amazoncognito.com/oauth2/token"
        )
        self._credentials = credentials
        self._clock = clock
        self._lock = Lock()
        self._authorization = ""
        self._refresh_at = 0.0

    def sync_auth_flow(
        self, request: httpx.Request
    ) -> Generator[httpx.Request, httpx.Response, None]:
        self._require_read(request)
        authorization = yield from self._bearer()
        request.headers["Authorization"] = authorization
        reply = yield request
        if reply.status_code == httpx.codes.UNAUTHORIZED:
            request.headers["Authorization"] = yield from self._bearer(authorization)
            yield request

    def _require_read(self, request: httpx.Request) -> None:
        url = request.url
        route = M2mRoute.match(request.method, url.path)
        if (
            request.method != "GET"
            or url.scheme != "https"
            or url.host != self._host
            or url.port is not None
            or url.userinfo
            or route is None
            or route.scope != READ
        ):
            raise ValueError("Expected a Celcer read request")

    def _bearer(self, rejected: str = "") -> Generator[httpx.Request, httpx.Response, str]:
        with self._lock:
            now = self._clock()
            if self._authorization != rejected and now < self._refresh_at:
                return self._authorization
            self._refresh_at = 0.0
            grant = httpx.Request(
                "POST",
                self._endpoint,
                data={"grant_type": "client_credentials", "scope": READ},
                extensions={"timeout": TOKEN_TIMEOUT.as_dict()},
            )
            reply = yield next(self._credentials.auth_flow(grant))
            reply.raise_for_status()
            reply.read()
            match reply.json():
                case {
                    "access_token": str(token),
                    "expires_in": int(lifetime),
                    "token_type": "Bearer",
                } if token and type(lifetime) is int and lifetime > 0:
                    self._authorization = f"Bearer {token}"
                    self._refresh_at = now + lifetime * REFRESH_FRACTION
                    return self._authorization
            raise ValueError("Invalid Cognito token response")
