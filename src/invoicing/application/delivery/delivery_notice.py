from dataclasses import dataclass

from invoicing.application.document_progress import DocumentProgress
from invoicing.domain.document_family import DocumentFamily
from invoicing.ports.objects.object_ref import ObjectRef


@dataclass(frozen=True, slots=True)
class DeliveryNotice:
    progress: DocumentProgress
    request_id: str
    intent_id: str
    recipient: str | None
    attachments: tuple[ObjectRef, ...]
    authorized: bool
    retry_attempt_id: str | None = None
    confirmed_rejection: bool = False
    resumed_attempt_id: str | None = None
    family: DocumentFamily = DocumentFamily.INVOICE

    @property
    def possible_duplicate(self) -> bool:
        return self.retry_attempt_id is not None and not self.confirmed_rejection

    @property
    def attempt_id(self) -> str:
        return self.resumed_attempt_id or self.queued_attempt_id

    @property
    def queued_attempt_id(self) -> str:
        return self.retry_attempt_id or self.intent_id

    @property
    def prefix(self) -> str:
        root = f"deliveries/{self.progress.target.environment}/{self.progress.identifier}"
        return f"{root}/{self.request_id}"
