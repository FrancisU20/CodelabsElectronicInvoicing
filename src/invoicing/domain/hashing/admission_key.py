import re
from dataclasses import dataclass
from hashlib import sha256

from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes

IDEMPOTENCY_KEY = re.compile(r"[ -~]{1,255}")


@dataclass(frozen=True, slots=True)
class AdmissionKey:
    fiscal_environment: str
    issuer_id: str
    client_id: str
    operation: str
    idempotency_key: str

    def encode(self) -> str:
        if not IDEMPOTENCY_KEY.fullmatch(self.idempotency_key):
            raise ValueError("Idempotency-Key must contain 1 to 255 printable ASCII characters")
        fields: JsonValue = [
            self.fiscal_environment,
            self.issuer_id,
            self.client_id,
            self.operation,
            self.idempotency_key,
        ]
        return sha256(canonical_json_bytes(fields)).hexdigest()
