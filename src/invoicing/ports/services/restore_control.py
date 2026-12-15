from typing import Protocol

from invoicing.ports.services.control_params import ControlParams
from invoicing.ports.services.email_control import EmailControl


class RestoreControl(ControlParams, Protocol):
    def read_current_email_control(self) -> EmailControl: ...

    def transition_email_control(self, expected: EmailControl, target: EmailControl) -> None: ...
