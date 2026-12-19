from dataclasses import dataclass
from datetime import datetime
from json import loads

from invoicing.domain.hashing.canonical_json import canonical_json_bytes


@dataclass(frozen=True, slots=True)
class PlanLine:
    decision_key: str
    admission_key: str
    at: datetime
    document_id: str
    digest: str

    def encode(self) -> bytes:
        return canonical_json_bytes(
            {
                "decisionKey": self.decision_key,
                "admissionKey": self.admission_key,
                "at": self.at.isoformat(),
                "documentId": self.document_id,
                "digest": self.digest,
            }
        )

    @classmethod
    def read(cls, content: bytes, prefix: str) -> "PlanLine":
        match loads(content):
            case {
                "decisionKey": str(key),
                "admissionKey": str(owner),
                "at": str(stamp),
                "documentId": str(identifier),
                "digest": str(digest),
            }:
                instant = datetime.fromisoformat(stamp)
                if (
                    owner
                    and "/" not in owner
                    and key == f"{prefix}{owner}/decision.json"
                    and instant.utcoffset() is not None
                    and identifier
                    and digest
                ):
                    return cls(key, owner, instant, identifier, digest)
        raise ValueError("Invalid admission plan entry")
