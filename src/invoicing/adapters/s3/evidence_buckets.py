from dataclasses import dataclass

from invoicing.application.templates.template_archive import TEMPLATE_EVIDENCE_PREFIX
from invoicing.ports.objects.object_unavailable import ObjectUnavailable


@dataclass(frozen=True, slots=True)
class EvidenceBuckets:
    journal: str
    fiscal: str
    staging: str | None = None

    def select(self, key: str) -> str:
        prefix = key.partition("/")[0]
        if prefix == "staging":
            if not self.staging or not self.journal:
                raise ObjectUnavailable()
            return self.staging
        if prefix in {"restores", "manifests", "admissions", "email-events", "suppressions"}:
            return self.journal
        if prefix in {
            "claim",
            "signing",
            "signed",
            "attempts",
            "authorized",
            "delivered",
            "deliveries",
            TEMPLATE_EVIDENCE_PREFIX,
        }:
            return self.fiscal
        raise ValueError("Unrecognized evidence prefix")
