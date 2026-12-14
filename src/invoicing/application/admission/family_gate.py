from invoicing.application.admission.admission_error import (
    CREDIT_NOTE_DISABLED,
    REMISSION_GUIDE_DISABLED,
    WITHHOLDING_DISABLED,
    AdmissionError,
)
from invoicing.domain.document_family import DocumentFamily
from invoicing.ports.state.state_item import StateItem

CREDIT_NOTE_ENABLED = "creditNoteEnabled"
WITHHOLDING_ENABLED = "withholdingEnabled"
FAMILY_GATES: dict[DocumentFamily, tuple[str, str]] = {
    DocumentFamily.CREDIT_NOTE: (CREDIT_NOTE_ENABLED, CREDIT_NOTE_DISABLED),
    DocumentFamily.REMISSION_GUIDE: ("remissionGuideEnabled", REMISSION_GUIDE_DISABLED),
    DocumentFamily.WITHHOLDING: (WITHHOLDING_ENABLED, WITHHOLDING_DISABLED),
}


def require_family_enabled(profile: StateItem | None, family: DocumentFamily) -> None:
    attribute, code = FAMILY_GATES[family]
    if profile is None or profile.attributes.get(attribute) is not True:
        raise AdmissionError(code)
