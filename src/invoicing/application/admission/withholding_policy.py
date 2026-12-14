import re
from datetime import date, datetime

from invoicing.application.admission.admission_error import (
    WITHHOLDING_FOREIGN_PAYMENT_NOT_SUPPORTED,
    WITHHOLDING_SUPPORT_NOT_SUPPORTED,
    AdmissionError,
)
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.domain.withholding.withholding_payload import rows

FISCAL_PERIOD = re.compile(r"(?:0[1-9]|1[0-2])/20[0-9]{2}")
FOREIGN_FIELDS = frozenset(
    {
        "tipoRegi",
        "paisEfecPago",
        "aplicConvDobTrib",
        "pagExtSujRetNorLeg",
        "pagoRegFis",
    }
)
REIMBURSEMENT_FIELDS = frozenset(
    {
        "reembolsos",
        "totalComprobantesReembolso",
        "totalBaseImponibleReembolso",
        "totalImpuestoReembolso",
    }
)


def require_domestic_invoice_support(payload: dict[str, PayloadValue]) -> None:
    if payload.get("tipoIdentificacionSujetoRetenido") == "08" or FOREIGN_FIELDS & payload.keys():
        raise AdmissionError(WITHHOLDING_FOREIGN_PAYMENT_NOT_SUPPORTED)
    if "maquinaFiscal" in payload or REIMBURSEMENT_FIELDS & payload.keys():
        raise AdmissionError(WITHHOLDING_SUPPORT_NOT_SUPPORTED)
    supports = payload.get("docsSustento")
    if not isinstance(supports, list) or not supports:
        raise ValueError("Withholding requires supporting documents")
    tuple(map(_require_domestic_invoice, supports))


def _require_domestic_invoice(support: PayloadValue) -> None:
    if not isinstance(support, dict):
        raise ValueError("Invalid withholding support")
    kind, location = support.get("codDocSustento"), support.get("pagoLocExt")
    if not isinstance(kind, str) or not isinstance(location, str):
        raise ValueError("Withholding support requires document and payment codes")
    if kind != "01" or REIMBURSEMENT_FIELDS & support.keys() or "maquinaFiscal" in support:
        raise AdmissionError(WITHHOLDING_SUPPORT_NOT_SUPPORTED)
    if location != "01" or FOREIGN_FIELDS & support.keys():
        raise AdmissionError(WITHHOLDING_FOREIGN_PAYMENT_NOT_SUPPORTED)


def validate_withholding(payload: dict[str, JsonValue], issue_date: date) -> None:
    period = payload.get("periodoFiscal")
    if not isinstance(period, str) or not FISCAL_PERIOD.fullmatch(period):
        raise ValueError("Invalid withholding fiscal period")
    if payload.get("parteRel") not in ("SI", "NO"):
        raise ValueError("Invalid withholding related-party field")
    if any(_support_date(support) > issue_date for support in rows(payload.get("docsSustento"))):
        raise ValueError("Withholding support was issued after the receipt")


def _support_date(support: dict[str, JsonValue]) -> date:
    value = support.get("fechaEmisionDocSustento")
    if not isinstance(value, str):
        raise ValueError("Withholding support requires an issue date")
    parsed = datetime.strptime(value, "%d/%m/%Y").date()
    if parsed.strftime("%d/%m/%Y") != value:
        raise ValueError("Invalid withholding support date")
    return parsed
