from invoicing.application.admission.admission_error import (
    PURCHASE_SETTLEMENT_FOREIGN_SUPPLIER_NOT_SUPPORTED,
    PURCHASE_SETTLEMENT_REIMBURSEMENT_NOT_SUPPORTED,
    PURCHASE_SETTLEMENT_RUC_SUPPLIER_NOT_SUPPORTED,
    AdmissionError,
)
from invoicing.application.admission.withholding_policy import REIMBURSEMENT_FIELDS
from invoicing.domain.hashing.canonical_json import PayloadValue
from invoicing.domain.invoice.invoice_amount import optional_text
from invoicing.domain.invoice.invoice_body import BUYER_FIELDS

LOCAL_SUPPLIER_TYPES = ("05", "06")
RUC_SUPPLIER = "04"
FOREIGN_SUPPLIER = "08"
LOCAL_PURCHASE = "LOCAL_NON_ISSUING_SUPPLIER"
UNSUPPORTED_FIELDS = frozenset((*BUYER_FIELDS, "placa", "maquinaFiscal", "tipoNegociable"))


def validate_settlement(payload: dict[str, PayloadValue]) -> None:
    kind = payload.get("tipoIdentificacionProveedor")
    if kind == RUC_SUPPLIER:
        raise AdmissionError(PURCHASE_SETTLEMENT_RUC_SUPPLIER_NOT_SUPPORTED)
    if kind == FOREIGN_SUPPLIER:
        raise AdmissionError(PURCHASE_SETTLEMENT_FOREIGN_SUPPLIER_NOT_SUPPORTED)
    if "codDocReembolso" in payload or REIMBURSEMENT_FIELDS.intersection(payload):
        raise AdmissionError(PURCHASE_SETTLEMENT_REIMBURSEMENT_NOT_SUPPORTED)
    if (
        kind not in LOCAL_SUPPLIER_TYPES
        or payload.get("purchaseReason") != LOCAL_PURCHASE
        or UNSUPPORTED_FIELDS.intersection(payload)
    ):
        raise ValueError("Invalid local purchase settlement")
    if optional_text(payload.get("direccionProveedor"), 300) is None:
        raise ValueError("Missing supplier address")
