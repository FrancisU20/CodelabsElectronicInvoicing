import re
from datetime import date, datetime

from invoicing.application.admission.admission_error import (
    WITHHOLDING_FOREIGN_PAYMENT_NOT_SUPPORTED,
    WITHHOLDING_SUPPORT_NOT_SUPPORTED,
    AdmissionError,
)
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.domain.invoice.invoice_amount import amount, currency
from invoicing.domain.withholding.withholding_payload import rows

SUPPORT_DOCUMENTS = {"01", "03"}
DIVIDEND_SUPPORT = "10"
BANANA_WITHHOLDING_CODES = ("338", "340", "341", "342", "342A", "342B")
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
    if (
        kind not in SUPPORT_DOCUMENTS
        or support.get("codSustento") == DIVIDEND_SUPPORT
        or _requires_banana_purchase(support.get("retenciones"))
        or REIMBURSEMENT_FIELDS & support.keys()
        or "maquinaFiscal" in support
    ):
        raise AdmissionError(WITHHOLDING_SUPPORT_NOT_SUPPORTED)
    if location != "01" or FOREIGN_FIELDS & support.keys():
        raise AdmissionError(WITHHOLDING_FOREIGN_PAYMENT_NOT_SUPPORTED)


def _requires_banana_purchase(retentions: PayloadValue) -> bool:
    return isinstance(retentions, list) and any(
        isinstance(entry, dict) and entry.get("codigoRetencion") in BANANA_WITHHOLDING_CODES
        for entry in retentions
    )


def validate_withholding(payload: dict[str, JsonValue], issue_date: date) -> None:
    period = payload.get("periodoFiscal")
    if not isinstance(period, str) or not FISCAL_PERIOD.fullmatch(period):
        raise ValueError("Invalid withholding fiscal period")
    if payload.get("parteRel") not in ("SI", "NO"):
        raise ValueError("Invalid withholding related-party field")
    supports = rows(payload.get("docsSustento"))
    if any(_support_date(support) > issue_date for support in supports):
        raise ValueError("Withholding support was issued after the receipt")
    if any(
        _incorrect_amount(entry)
        for support in supports
        for entry in rows(support.get("retenciones"))
    ):
        raise ValueError("Incorrect withheld amount")


def _incorrect_amount(entry: dict[str, JsonValue]) -> bool:
    base = amount(entry.get("baseImponible"))
    percentage = amount(entry.get("porcentajeRetener"))
    return amount(entry.get("valorRetenido")) != currency(base * percentage / 100)


def _support_date(support: dict[str, JsonValue]) -> date:
    value = support.get("fechaEmisionDocSustento")
    if not isinstance(value, str):
        raise ValueError("Withholding support requires an issue date")
    parsed = datetime.strptime(value, "%d/%m/%Y").date()
    if parsed.strftime("%d/%m/%Y") != value:
        raise ValueError("Invalid withholding support date")
    return parsed
