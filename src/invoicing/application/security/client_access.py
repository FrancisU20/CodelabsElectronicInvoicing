from collections import OrderedDict
from datetime import datetime, timedelta

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.security.access_error import AccessError
from invoicing.application.security.access_error_code import AccessErrorCode
from invoicing.application.security.token_claims import (
    DEFAULT_TOKEN_SECONDS,
    EVALUATED_INTEGRATION,
    EXTENDED_TOKEN_SECONDS,
    TokenClaims,
)
from invoicing.ports.services.clock import Clock
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore

CACHE_TTL = timedelta(seconds=30)
CACHE_MAX_ENTRIES = 1024


class ClientAccess:
    def __init__(self, store: StateStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock
        self._cache: OrderedDict[StateKey, tuple[datetime, StateItem | None]] = OrderedDict()

    def profile(self, client_id: str, *, fresh: bool = False) -> StateItem:
        profile = self._read(StateKey(f"CLIENT#{client_id}", "PROFILE"), fresh=fresh)
        if profile is None or "disabledAt" in profile.attributes:
            raise AccessError(AccessErrorCode.CLIENT_DISABLED)
        return profile

    def authenticate(self, token: TokenClaims, *, fresh: bool) -> None:
        profile = self.profile(token.client_id, fresh=fresh)
        cutoff = profile.attributes.get("tokensValidAfter", 0)
        if type(cutoff) is not int or cutoff < 0:
            raise AccessError(AccessErrorCode.INVALID_TOKEN)
        policy = profile.attributes.get("tokenProfile")
        maximum = (
            EXTENDED_TOKEN_SECONDS if policy == EVALUATED_INTEGRATION else DEFAULT_TOKEN_SECONDS
        )
        token.validate_times(now=self._clock.now().timestamp(), cutoff=cutoff, maximum=maximum)

    def permits(self, client_id: str, target: AdmissionTarget, *, fresh: bool) -> bool:
        key = StateKey(f"CLIENT#{client_id}", f"ISSUER#{target.issuer_id}#{target.environment}")
        return self._read(key, fresh=fresh) is not None

    def checked_at(self) -> datetime:
        return self._clock.now()

    def read_strong(self, key: StateKey) -> StateItem | None:
        return self._read(key, fresh=True)

    def _read(self, key: StateKey, *, fresh: bool) -> StateItem | None:
        started = self._clock.now()
        cached = None if fresh else self._cache.get(key)
        if cached is not None and started < cached[0]:
            self._cache.move_to_end(key)
            return cached[1]
        try:
            stored = self._store.get_strong(key)
        except Exception:
            raise AccessError(AccessErrorCode.AUTHORIZATION_UNAVAILABLE) from None
        if not fresh:
            self._cache[key] = (started + CACHE_TTL, stored)
            self._cache.move_to_end(key)
            if len(self._cache) > CACHE_MAX_ENTRIES:
                self._cache.popitem(last=False)
        return stored
