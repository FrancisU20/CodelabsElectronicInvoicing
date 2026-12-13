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
    envelope: JsonValue = {
        "v": PAYLOAD_HASH_VERSION,
        "operation": normalize_payload(operation),
        "fiscalEnvironment": normalize_payload(fiscal_environment),
        "issuerId": normalize_payload(issuer_id),
        "body": normalize_payload(body),
    }
    digest = sha256(canonical_json_bytes(envelope)).hexdigest()
    return f"{PAYLOAD_HASH_PREFIX}{digest}"
