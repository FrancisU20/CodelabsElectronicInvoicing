from typing import Protocol

from invoicing.ports.services.fiscal_environment import FiscalEnvironment


class SriAuthorizer(Protocol):
    def authorize(self, environment: FiscalEnvironment, access_key: str) -> bytes | None: ...
