import json

from invoicing.domain.hashing.canonical_json import JsonValue


def serialize_document(document: JsonValue) -> bytes:
    return f"{json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True)}\n".encode()
