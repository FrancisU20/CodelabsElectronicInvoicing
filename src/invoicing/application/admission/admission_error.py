from typing import Final

IN_PROGRESS: Final = "ADMISSION_IN_PROGRESS"
ABANDONED: Final = "ADMISSION_ABANDONED"
KEY_REUSED: Final = "IDEMPOTENCY_KEY_REUSED"
BUSINESS_CONFLICT: Final = "BUSINESS_KEY_CONFLICT"
NOT_CONFIRMED: Final = "ADMISSION_NOT_CONFIRMED"
NOT_FOUND: Final = "DOCUMENT_NOT_FOUND"
DOCUMENT_TOO_LARGE: Final = "DOCUMENT_TOO_LARGE"
UNAVAILABLE: Final = "ADMISSION_UNAVAILABLE"


class AdmissionError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code
