from re import findall
from unittest.mock import patch

import pytest
from reportlab import rl_config
from reportlab.lib.rl_accel import escapePDF

from invoicing.adapters.ride.branded_invoice_layout import DETAIL_WIDTHS, BrandedInvoiceLayout
from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.adapters.ride.ride_grid import AMOUNT, paragraph
from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from tests.acceptance.test_credit_note import _note_payload
from tests.acceptance.test_debit_note import NOTE
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_purchase_settlement import SETTLEMENT
from tests.acceptance.test_remission_guide import GUIDE
from tests.acceptance.test_sign_invoice import ISSUER
from tests.acceptance.test_withholding_delivery import RECEIPT
from tests.acceptance.test_withholding_schema import RETENTION, SUPPORT
from tools.preview_delivery_templates import BRAND, ride_template

REFERENCE = {"numDocModificado": "001-001-000001042", "fechaEmisionDocSustento": "10/12/2026"}


@pytest.mark.arch("§9 §10.5")
@pytest.mark.parametrize(
    "payload,expected",
    [
        (SETTLEMENT, ("PROVEEDOR", "VENDEDOR SINTETICO", "1.15")),
        ({**_note_payload("original"), **REFERENCE}, ("Motivo", "001-001-000001042", "1.15")),
        ({**NOTE, **REFERENCE}, ("INTERES", "RECARGO", "2.30")),
        (GUIDE, ("CARGA SINTETICA", "ABC1234", "CAJA SINTETICA", "001-002-000000001")),
        (
            RECEIPT,
            ("SUJETO SINTETICO", "Factura", "Liquidación de compra", "Total retenido", "22.50"),
        ),
    ],
    ids=["settlement", "credit", "debit", "guide", "withholding"],
)
def test_branded_ride_keeps_the_family_details(
    payload: dict[str, JsonValue], expected: tuple[str, ...]
) -> None:
    family = DocumentFamily(str(payload["documentType"]))
    key = InvoiceNumber.read(SCOPE, payload, family).access_key("12345678")
    content = SriInvoiceXml().render(ISSUER, key, payload)
    style = ride_template()
    layout = BrandedInvoiceLayout(style, (BRAND / "ride-wordmark.png").read_bytes())
    with patch.object(rl_config, "pageCompression", 0):
        pdf = InvoiceRide(layout).render(
            content, authorization_number=key, authorization_timestamp="10/12/2026 10:30:00"
        )
    assert b"/Subtype /Image" in pdf
    assert len(findall(rb"/Type /Page\b", pdf)) == 1
    assert all(
        escapePDF(value.encode("cp1252")).encode() in pdf
        for value in (*expected, style.footer, "RUC Proveedor", key)
    )


@pytest.mark.arch("§9 §10.5")
def test_branded_withholding_repeats_support_on_each_page() -> None:
    payload: dict[str, JsonValue] = {
        **RECEIPT,
        "docsSustento": [{**SUPPORT, "retenciones": [RETENTION] * 40}],
    }
    key = InvoiceNumber.read(SCOPE, payload, DocumentFamily.WITHHOLDING).access_key("12345678")
    content = SriInvoiceXml().render(ISSUER, key, payload)
    layout = BrandedInvoiceLayout(ride_template(), (BRAND / "ride-wordmark.png").read_bytes())
    with patch.object(rl_config, "pageCompression", 0):
        pdf = InvoiceRide(layout).render(
            content, authorization_number=key, authorization_timestamp="10/12/2026 10:30:00"
        )
    assert pdf.count(b"001001000000001") == len(findall(rb"/Type /Page\b", pdf)) >= 2


@pytest.mark.arch("§9 §10.5")
def test_branded_detail_keeps_a_four_digit_quantity_on_one_line() -> None:
    quantity = paragraph("1000.000000", AMOUNT)
    horizontal_padding = 12
    _, height = quantity.wrap(DETAIL_WIDTHS[3] - horizontal_padding, 100)
    assert height == AMOUNT.leading
