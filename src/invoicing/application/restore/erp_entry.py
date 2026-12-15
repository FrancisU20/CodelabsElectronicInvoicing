from dataclasses import dataclass

from invoicing.application.document_progress import DocumentProgress


@dataclass(frozen=True, slots=True)
class ErpEntry:
    progress: DocumentProgress
    access_key: str
    sent_revision: int

    @property
    def pending(self) -> bool:
        return self.progress.revision == self.sent_revision + 1
