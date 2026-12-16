from unittest.mock import Mock

from invoicing.application.delivery.recipient_cipher import RecipientCipher
from invoicing.ports.services.email_control import EmailControl
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.ingress_mode import IngressMode
from tests.fakes.memory_recipient_encryption import MemoryRecipientEncryption


def cipher() -> RecipientCipher:
    return RecipientCipher(MemoryRecipientEncryption(bytes(range(32))), bytes(reversed(range(32))))


def control(*, brevo: bool = False, generation: int = 2) -> Mock:
    control = Mock()
    control.read_email_control.return_value = EmailControl(
        EmailControlMode.FORCE_BREVO if brevo else EmailControlMode.OPEN,
        True,
        True,
        generation,
        IngressMode.S3_THEN_TABLE,
    )
    return control
