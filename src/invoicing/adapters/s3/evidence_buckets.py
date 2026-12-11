from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EvidenceBuckets:
    journal: str
    fiscal: str

    def select(self, key: str) -> str:
        prefix = key.partition("/")[0]
        if prefix in {"admissions", "email-events", "suppressions"}:
            return self.journal
        if prefix in {"claim", "signed", "attempts", "authorized", "delivered", "deliveries"}:
            return self.fiscal
        raise ValueError("Unrecognized evidence prefix")
