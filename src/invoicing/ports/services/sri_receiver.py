from typing import Protocol

from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.sri_reception import SriReception


class SriReceiver(Protocol):
    def receive(self, environment: FiscalEnvironment, signed_xml: bytes) -> SriReception: ...
