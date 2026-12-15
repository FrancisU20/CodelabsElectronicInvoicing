from hashlib import sha256

from invoicing.domain.hashing.canonical_json import (
    JsonValue,
    PayloadValue,
    canonical_json_bytes,
    normalize_payload,
)

PAYLOAD_HASH_VERSION = 1
PAYLOAD_HASH_PREFIX = "c14n-v1:"


def payload_hash(
    operation: str, fiscal_environment: str, issuer_id: str, body: PayloadValue
) -> str:
    encoded = payload_envelope(operation, fiscal_environment, issuer_id, body)
    return f"{PAYLOAD_HASH_PREFIX}{sha256(encoded).hexdigest()}"


def payload_envelope(
    operation: str, fiscal_environment: str, issuer_id: str, body: PayloadValue
) -> bytes:
    envelope: JsonValue = {
        "v": PAYLOAD_HASH_VERSION,
        "operation": normalize_payload(operation),
        "fiscalEnvironment": normalize_payload(fiscal_environment),
        "issuerId": normalize_payload(issuer_id),
        "body": normalize_payload(body),
    }
    return canonical_json_bytes(envelope)
