from typing import Protocol

from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.sri_authorization import SriAuthorization
from invoicing.ports.services.sri_reception import SriReception


class SriClient(Protocol):
    def receive(self, environment: FiscalEnvironment, signed_xml: bytes) -> SriReception: ...

    def authorize(self, environment: FiscalEnvironment, access_key: str) -> SriAuthorization: ...
