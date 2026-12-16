from dataclasses import dataclass

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_store import StateStore


@dataclass(frozen=True, slots=True)
class DocumentProgress:
    target: AdmissionTarget
    identifier: str
    revision: int

    def matches(self, header: StateItem) -> bool:
        return (
            header.key == document_header_key(self.identifier)
            and header.attributes.get("issuerId") == self.target.issuer_id
            and header.attributes.get("fiscalEnvironment") == self.target.environment
            and header.attributes.get("revision") == self.revision
        )

    def current_header(self, store: StateStore) -> StateItem | None:
        header = store.get_strong(document_header_key(self.identifier))
        return header if header is not None and self.matches(header) else None
