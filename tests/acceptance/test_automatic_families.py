import json
from dataclasses import replace
from datetime import timedelta

import pytest

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.family_gate import FAMILY_GATES
from invoicing.application.series.numbering_mode import NumberingMode
from invoicing.domain.access_key import AccessKey
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.handlers.m2m_route import (
    CREDIT_NOTE,
    DEBIT_NOTE,
    PURCHASE_SETTLEMENT,
    WAYBILL,
    WITHHOLDING,
)
from invoicing.ports.services.certificate_material import CertificateMaterial
from invoicing.ports.state.state_changes import StateChanges
from tests.acceptance.test_credit_note import (
    SOURCE,
    _authorized_invoice,
    _intent_for,
    _note_payload,
    _process_fiscal,
)
from tests.acceptance.test_debit_note import NOTE
from tests.acceptance.test_production_lifecycle import _submit
from tests.acceptance.test_purchase_settlement import SETTLEMENT
from tests.acceptance.test_remission_guide import GUIDE
from tests.acceptance.test_series_turn import CUT, SERIES
from tests.acceptance.test_sign_invoice import SigningTestRig
from tests.acceptance.test_sign_invoice import identity as identity
from tests.acceptance.test_withholding_schema import PAYLOAD as RETENTION


@pytest.mark.arch("§7.2")
@pytest.mark.parametrize(
    ("route", "content"),
    [
        (CREDIT_NOTE, _note_payload(SOURCE)),
        (DEBIT_NOTE, NOTE),
        (PURCHASE_SETTLEMENT, SETTLEMENT),
        (WAYBILL, GUIDE),
        (WITHHOLDING, RETENTION),
    ],
)
def test_every_other_family_takes_its_number_automatically(
    identity: tuple[CertificateMaterial, str], route: str, content: dict[str, JsonValue]
) -> None:
    rig = SigningTestRig(identity)
    notes = (CREDIT_NOTE, DEBIT_NOTE)
    source = {"modifiedDocumentId": _authorized_invoice(rig)} if route in notes else {}
    family = DocumentFamily(str(content["documentType"]))
    series = replace(SERIES, document_type=family)
    rig.series.clock.advance(timedelta(hours=12))
    rig.patch_profile(StateChanges(assign={FAMILY_GATES[family][0]: True}))
    rig.series.initializer.execute(series, CUT, mode=NumberingMode.AUTOMATIC)
    numbered = {**content, **source}
    unnumbered = {field: value for field, value in numbered.items() if field != "secuencial"}

    assert _submit(rig, route, numbered, "numbered").status_code == 400
    admitted = _submit(rig, route, unnumbered)
    assert admitted.status_code == 202, admitted.body
    document = json.loads(admitted.body)["id"]
    (initial,) = rig.series.intents(document)
    _process_fiscal(rig, initial)
    _process_fiscal(rig, _intent_for(rig, document, "INVOICE", skip=initial))
    key = AccessKey.decode(rig.access_key(document))
    assert (key.document_type, key.sequential) == (family, "000001042")
    assert rig.series.attributes(series.number(1042))["documentId"] == document
    assert rig.series.attributes(document_header_key(document))["sequential"] == 1042
