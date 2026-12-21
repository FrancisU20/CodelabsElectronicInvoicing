from dataclasses import dataclass

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.dispatch.dispatch_settings import RECEIVE_OPERATION
from invoicing.application.document_progress import DocumentProgress
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class DispatchPermit:
    document: DocumentProgress
    attempt_id: str
    lane: DispatchLane
    operation: str = RECEIVE_OPERATION
    poll_due: int | None = None

    @property
    def header(self) -> StateKey:
        return document_header_key(self.document.identifier)

    @property
    def attempt(self) -> StateKey:
        return StateKey(self.header.partition_key, f"ATTEMPT#{self.attempt_id}")

    @property
    def environment_partition(self) -> str:
        return f"SOAP_LIMIT#{self.document.target.environment}#{self.operation}"

    @property
    def issuer_partition(self) -> str:
        return f"{self.environment_partition}#ISSUER#{self.document.target.issuer_id}"
