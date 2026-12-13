from dataclasses import dataclass

from invoicing.application.templates.template_archive import TEMPLATE_EVIDENCE_PREFIX


@dataclass(frozen=True, slots=True)
class EvidenceBuckets:
    journal: str
    fiscal: str

    def select(self, key: str) -> str:
        prefix = key.partition("/")[0]
        if prefix in {"admissions", "email-events", "suppressions"}:
            return self.journal
        if prefix in {
            "claim",
            "signed",
            "attempts",
            "authorized",
            "delivered",
            "deliveries",
            TEMPLATE_EVIDENCE_PREFIX,
        }:
            return self.fiscal
        raise ValueError("Unrecognized evidence prefix")
