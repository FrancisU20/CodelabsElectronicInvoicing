from typing import Protocol

from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.sri_authorization import SriAuthorization
from invoicing.ports.services.sri_receiver import SriReceiver


class SriClient(SriReceiver, Protocol):
    def authorize(self, environment: FiscalEnvironment, access_key: str) -> SriAuthorization: ...
