from invoicing.domain.hashing.canonical_json import JsonValue

INVOICE_MAPPER_ARN = "INVOICE_MAPPER_ARN"
INVOICE_MAPPER_CLIENT = "INVOICE_MAPPER_CLIENT"
INVOICE_MAPPER_ISSUER = "INVOICE_MAPPER_ISSUER"


def invoice_mapping_message(body: str) -> dict[str, JsonValue]:
    return {"body": body}


def invoice_mapping_body(message: JsonValue) -> str:
    if not isinstance(message, dict) or len(message) != 1:
        raise ValueError("Invalid invoice mapping envelope")
    match message:
        case {"body": str(body)}:
            return body
        case _:
            raise ValueError("Invalid invoice mapping envelope")
