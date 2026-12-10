from typing import Protocol

from invoicing.ports.services.email_control import EmailControl


class ControlParams(Protocol):
    def read_email_control(self) -> EmailControl: ...
