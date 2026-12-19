from dataclasses import dataclass

from invoicing.application.signing.custody_policy import CustodyPolicy


@dataclass(frozen=True, slots=True)
class AdmissionAnchor:
    document_id: str
    digest: str
    activation_generation: int
    client_id: str | None
    business_reference: str | None
    operation: str | None = None
    base_revision: int | None = None
    custody: CustodyPolicy = CustodyPolicy()
