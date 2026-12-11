from email.errors import MessageError
from email.headerregistry import Address

from invoicing.domain.hashing.canonical_json import JsonValue

DELIVERY_EMAIL = "deliveryEmail"


def delivery_recipient(payload: dict[str, JsonValue]) -> str | None:
    recipient = payload.get(DELIVERY_EMAIL)
    if recipient is None:
        return None
    if not isinstance(recipient, str) or len(recipient) > 254:
        raise ValueError("Invalid delivery address")
    try:
        address = Address(addr_spec=recipient.strip())
    except (ValueError, MessageError):
        raise ValueError("Invalid delivery address") from None
    if not address.username or not address.domain or address.addr_spec != recipient.strip():
        raise ValueError("Invalid delivery address")
    return address.addr_spec
