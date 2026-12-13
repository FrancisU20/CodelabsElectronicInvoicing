from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from invoicing.application.security.access_error import AccessError
from invoicing.application.security.access_error_code import AccessErrorCode
from invoicing.domain.hashing.canonical_json import JsonValue

DEFAULT_TOKEN_SECONDS = 4 * 3600
EXTENDED_TOKEN_SECONDS = 24 * 3600
EVALUATED_INTEGRATION = "EVALUATED_INTEGRATION"


@dataclass(frozen=True, slots=True)
class TokenClaims:
    client_id: str
    scopes: frozenset[str]
    raw: Mapping[str, JsonValue]

    @classmethod
    def read(cls, claims: Mapping[str, JsonValue]) -> TokenClaims:
        client = claims.get("client_id")
        if claims.get("token_use") != "access" or not isinstance(client, str) or not client.strip():
            raise AccessError(AccessErrorCode.INVALID_TOKEN)
        scopes = claims.get("scope")
        return cls(
            client, frozenset(scopes.split()) if isinstance(scopes, str) else frozenset(), claims
        )

    def require_scope(self, scope: str) -> None:
        if scope not in self.scopes:
            raise AccessError(AccessErrorCode.INSUFFICIENT_SCOPE)

    def validate_times(self, *, now: float, cutoff: int, maximum: int) -> None:
        issued, expiry = self._seconds("iat"), self._seconds("exp")
        if not cutoff <= issued <= now < expiry or expiry - issued > maximum:
            raise AccessError(AccessErrorCode.INVALID_TOKEN)

    def _seconds(self, claim: str) -> int:
        value = self.raw.get(claim)
        if type(value) is int and value >= 0:
            return value
        if isinstance(value, str) and len(value) <= 20 and value.isascii() and value.isdecimal():
            return int(value)
        raise AccessError(AccessErrorCode.INVALID_TOKEN)
