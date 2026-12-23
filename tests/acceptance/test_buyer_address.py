import json
from unittest.mock import patch

import pytest
from lxml import etree
from reportlab import rl_config

from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.domain.hashing.canonical_json import JsonValue
from tests.acceptance.test_invoice_admission import BODY, SCOPE
from tests.acceptance.test_series_turn import SeriesTestRig
from tests.acceptance.test_sign_invoice import ISSUER, PAYLOAD

pytestmark = pytest.mark.arch("§2 §4.1")
ADDRESS = "AVENIDA SINTETICA 123"


def test_buyer_address_reaches_the_xml_and_the_pdf() -> None:
    renderer = SriInvoiceXml()
    payload = {**PAYLOAD, "direccionComprador": ADDRESS}
    key = InvoiceNumber.read(SCOPE, payload, "01").access_key("12345678")
    unsigned = renderer.render(ISSUER, key, payload)
    renderer.validate(unsigned)
    assert etree.fromstring(unsigned).findtext("infoFactura/direccionComprador") == ADDRESS
    with patch.object(rl_config, "pageCompression", 0):
        assert ADDRESS.encode() in InvoiceRide().render(unsigned)


def test_invoice_without_address_omits_the_element() -> None:
    key = InvoiceNumber.read(SCOPE, PAYLOAD, "01").access_key("12345678")
    assert b"direccionComprador" not in SriInvoiceXml().render(ISSUER, key, PAYLOAD)


@pytest.mark.parametrize("address", ["", "X" * 301, "UNO\nDOS", 5])
def test_invalid_buyer_address_is_rejected_on_admission(address: JsonValue) -> None:
    body = json.dumps({**json.loads(BODY), "direccionComprador": address})
    assert SeriesTestRig().invoice.post(SCOPE, "address", body).status_code == 400
