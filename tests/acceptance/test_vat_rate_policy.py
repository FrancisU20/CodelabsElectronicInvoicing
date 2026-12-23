import json

import pytest

from invoicing.application.admission.admission_error import VAT_RATE_MISMATCH, AdmissionError
from invoicing.application.admission.vat_rate_policy import require_vat_rates
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from tests.acceptance.test_invoice_admission import BODY, SCOPE
from tests.acceptance.test_series_turn import SERIES, SeriesTestRig

pytestmark = pytest.mark.arch("§2 §4.1")


def _tax(code: str, rate: str, field: str = "codigo") -> dict[str, JsonValue]:
    return {field: "2", "codigoPorcentaje": code, "tarifa": rate}


def _lines(code: str, rate: str) -> dict[str, JsonValue]:
    return {"detalles": [{"impuestos": [_tax(code, rate)]}]}


SUPPORT_TAX = _tax("4", "12", "codImpuestoDocSustento")


@pytest.mark.parametrize(
    ("family", "payload"),
    [
        (DocumentFamily.INVOICE, _lines("4", "12")),
        (DocumentFamily.INVOICE, _lines("0", "15")),
        (DocumentFamily.PURCHASE_SETTLEMENT, _lines("5", "15")),
        (DocumentFamily.CREDIT_NOTE, _lines("2", "15")),
        (DocumentFamily.DEBIT_NOTE, {"impuestos": [_tax("10", "15")]}),
        (DocumentFamily.WITHHOLDING, {"docsSustento": [{"impuestosDocSustento": [SUPPORT_TAX]}]}),
    ],
)
def test_rate_that_contradicts_its_vat_code_is_rejected(
    family: DocumentFamily, payload: dict[str, JsonValue]
) -> None:
    with pytest.raises(AdmissionError, match=VAT_RATE_MISMATCH):
        require_vat_rates(payload, family)


@pytest.mark.parametrize(
    ("code", "rate"),
    [
        ("0", "0.00"),
        ("2", "12"),
        ("3", "14"),
        ("4", "15.00"),
        ("5", "5"),
        ("6", "0"),
        ("7", "0"),
        ("8", "8"),
        ("10", "13"),
        ("99", "7"),
    ],
)
def test_official_pairs_and_codes_without_a_fixed_rate_pass(code: str, rate: str) -> None:
    require_vat_rates(_lines(code, rate), DocumentFamily.INVOICE)


def test_mismatched_rate_leaves_the_number_available() -> None:
    rig = SeriesTestRig()
    wrong = BODY.replace('"codigoPorcentaje":"0"', '"codigoPorcentaje":"4"')
    rejected = rig.invoice.post(SCOPE, "wrong-rate", wrong)
    assert (rejected.status_code, json.loads(rejected.body)["code"]) == (422, VAT_RATE_MISMATCH)
    assert rig.state.get_strong(SERIES.number(1042)) is None
    assert rig.invoice.post(SCOPE, "right-rate", BODY).status_code == 202
