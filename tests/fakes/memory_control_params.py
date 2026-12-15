from invoicing.ports.services.control_unavailable import ControlUnavailable
from invoicing.ports.services.email_control import EmailControl


class MemoryControlParams:
    def __init__(self, email_control: EmailControl | None = None) -> None:
        self._email_control = email_control

    def replace_email_control(self, email_control: EmailControl | None) -> None:
        self._email_control = email_control

    def read_email_control(self) -> EmailControl:
        control = self._email_control
        if control is None:
            raise ControlUnavailable("Email control parameter is unavailable")
        return control

    def read_current_email_control(self) -> EmailControl:
        return self.read_email_control()

    def transition_email_control(self, expected: EmailControl, target: EmailControl) -> None:
        if self.read_current_email_control() != expected:
            raise ControlUnavailable("Unexpected email control")
        self.replace_email_control(target)
