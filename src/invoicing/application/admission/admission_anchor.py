from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AdmissionAnchor:
    document_id: str
    digest: str
    activation_generation: int
    client_id: str | None
    business_reference: str | None
    operation: str | None = None
    base_revision: int | None = None
