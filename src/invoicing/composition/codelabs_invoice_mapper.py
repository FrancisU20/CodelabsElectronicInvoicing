from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.invoice_mapping_wire import (
    invoice_mapping_body,
    invoice_mapping_message,
)


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    return invoice_mapping_message(invoice_mapping_body(event))
