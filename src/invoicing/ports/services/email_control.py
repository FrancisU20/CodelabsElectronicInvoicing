from dataclasses import dataclass

from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.ingress_mode import IngressMode


@dataclass(frozen=True, slots=True)
class EmailControl:
    mode: EmailControlMode
    ses_enabled: bool
    brevo_enabled: bool
    ingress_generation: int
    ingress_mode: IngressMode
