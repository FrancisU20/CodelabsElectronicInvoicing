from invoicing.application.admission.admission_error import (
    CREDIT_NOTE_DISABLED,
    DEBIT_NOTE_DISABLED,
    PURCHASE_SETTLEMENT_DISABLED,
    PURCHASE_SETTLEMENT_PRODUCTION_BLOCKED,
    REMISSION_GUIDE_DISABLED,
    WITHHOLDING_DISABLED,
    AdmissionError,
)
from invoicing.domain.document_family import DocumentFamily
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem

REMISSION_GUIDE_ENABLED = "remissionGuideEnabled"
CREDIT_NOTE_ENABLED = "creditNoteEnabled"
DEBIT_NOTE_ENABLED = "debitNoteEnabled"
PURCHASE_SETTLEMENT_ENABLED = "purchaseSettlementEnabled"
WITHHOLDING_ENABLED = "withholdingEnabled"
CERTIFICATION_ONLY_FAMILIES = frozenset({DocumentFamily.PURCHASE_SETTLEMENT})
FAMILY_GATES: dict[DocumentFamily, tuple[str, str]] = {
    DocumentFamily.CREDIT_NOTE: (CREDIT_NOTE_ENABLED, CREDIT_NOTE_DISABLED),
    DocumentFamily.DEBIT_NOTE: (DEBIT_NOTE_ENABLED, DEBIT_NOTE_DISABLED),
    DocumentFamily.PURCHASE_SETTLEMENT: (PURCHASE_SETTLEMENT_ENABLED, PURCHASE_SETTLEMENT_DISABLED),
    DocumentFamily.REMISSION_GUIDE: (REMISSION_GUIDE_ENABLED, REMISSION_GUIDE_DISABLED),
    DocumentFamily.WITHHOLDING: (WITHHOLDING_ENABLED, WITHHOLDING_DISABLED),
}


def environment_allows_family(family: str, environment: FiscalEnvironment) -> bool:
    return (
        family not in CERTIFICATION_ONLY_FAMILIES or environment is FiscalEnvironment.CERTIFICATION
    )


def require_family_enabled(
    profile: StateItem | None, family: DocumentFamily, environment: FiscalEnvironment
) -> None:
    if not environment_allows_family(family, environment):
        raise AdmissionError(PURCHASE_SETTLEMENT_PRODUCTION_BLOCKED)
    attribute, code = FAMILY_GATES[family]
    if profile is None or profile.attributes.get(attribute) is not True:
        raise AdmissionError(code)
