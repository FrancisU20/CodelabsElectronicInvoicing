from datetime import datetime

from invoicing.application.due_index import epoch_ms
from invoicing.domain.dispatch.authorization_code import AuthorizationCode
from invoicing.domain.dispatch.correction_class import CorrectionClass
from invoicing.domain.dispatch.return_code import ReturnCode
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_item import StateItem

CORRECTION_CLASS = "correctionClass"
FIRST_REJECTED_AT = "firstRejectedAt"
ELECTRONIC_AGREEMENT_REQUIRED = "electronicMediaAgreementRequired"


def rejection_fields(
    status: FiscalStatus, header: StateItem | None, codes: tuple[str, ...], detected: datetime
) -> dict[str, str | int]:
    if status not in {FiscalStatus.RETURNED, FiscalStatus.NOT_AUTHORIZED}:
        return {}
    classes = _classes(status, codes) - {CorrectionClass.WARNING}
    classification = next(
        (candidate for candidate in _BLOCKING_CLASSES if candidate in classes),
        CorrectionClass.CORRECTABLE if classes else CorrectionClass.ESCALATE,
    )
    previous = header.attributes.get(FIRST_REJECTED_AT) if header is not None else None
    return {
        CORRECTION_CLASS: classification,
        ELECTRONIC_AGREEMENT_REQUIRED: int(
            status is FiscalStatus.RETURNED
            and ReturnCode.ELECTRONIC_MEDIA_AGREEMENT_MISSING in codes
        ),
        FIRST_REJECTED_AT: previous if type(previous) is int else epoch_ms(detected),
    }


def _classes(status: FiscalStatus, codes: tuple[str, ...]) -> set[CorrectionClass]:
    if status is FiscalStatus.RETURNED:
        return {
            ReturnCode(code).correction_class if code in ReturnCode else CorrectionClass.ESCALATE
            for code in codes
        }
    return {
        AuthorizationCode(code).correction_class
        if code in AuthorizationCode
        else CorrectionClass.ESCALATE
        for code in codes
    }


_BLOCKING_CLASSES = (
    CorrectionClass.RECONCILE,
    CorrectionClass.IMPEDIMENT,
    CorrectionClass.NOT_CORRECTABLE,
    CorrectionClass.PLATFORM_DEFECT,
    CorrectionClass.ESCALATE,
)
