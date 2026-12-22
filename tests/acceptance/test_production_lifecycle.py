import json
from dataclasses import replace

import pytest

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.document_actions.cancellation_state import (
    CANCELLATION_STATE,
    CancellationState,
)
from invoicing.domain.document_family import DocumentFamily
from invoicing.handlers.m2m_route import CANCELLATIONS, REDELIVERIES
from invoicing.ports.services.certificate_material import CertificateMaterial
from tests.acceptance.test_credit_note import _authorized_invoice, _post_note
from tests.acceptance.test_debit_note import NOTE
from tests.acceptance.test_document_actions import CANCEL, REDELIVER, _authorized_note, _post
from tests.acceptance.test_document_actions import _invoice as _identified_invoice
from tests.acceptance.test_invoice_correction import _correct, _returned, _submit_correction
from tests.acceptance.test_series_turn import CUT, SERIES
from tests.acceptance.test_sign_invoice import PAYLOAD, SigningTestRig
from tests.acceptance.test_sign_invoice import identity as identity
from tests.fakes.pilot_api_role import pilot_api_role

CONFIRMED = {**CANCEL, "outcome": CancellationState.CONFIRMED, "evidenceRef": "portal-0001"}


@pytest.fixture
def rig(identity: tuple[CertificateMaterial, str]) -> SigningTestRig:
    rig = SigningTestRig(identity)
    rig.series.invoice.pilot_series = "001-001"
    return rig


@pytest.mark.arch("§9")
def test_pilot_role_admits_a_credit_note(rig: SigningTestRig) -> None:
    invoice = _authorized_invoice(rig)
    rig.series.initializer.execute(replace(SERIES, document_type=DocumentFamily.CREDIT_NOTE), CUT)
    with pilot_api_role():
        assert _post_note(rig, invoice).status_code == 202
        assert _post_note(rig, invoice).headers["Idempotent-Replay"] == "true"


@pytest.mark.arch("§7.3 §9")
def test_pilot_role_corrects_a_returned_invoice(rig: SigningTestRig) -> None:
    document = _returned(rig)
    with pilot_api_role():
        assert _correct(rig, document, "pilot-correction").status_code == 202


@pytest.mark.arch("§6 §9")
def test_pilot_role_resends_and_cancels_a_credit_note(rig: SigningTestRig) -> None:
    note = _authorized_note(rig, _identified_invoice(rig))
    with pilot_api_role():
        resent = _post(rig, note, REDELIVERIES, REDELIVER)
        requested = _post(rig, note, CANCELLATIONS, CANCEL, transport="cancel")
        confirmed = _post(rig, note, CANCELLATIONS, CONFIRMED, transport="confirm")
    assert {resent.status_code, requested.status_code, confirmed.status_code} == {202}
    header = rig.series.attributes(document_header_key(note))
    assert header[CANCELLATION_STATE] == CancellationState.CONFIRMED


@pytest.mark.arch("§9")
@pytest.mark.parametrize("change", [{"ptoEmi": "002"}, {"documentType": DocumentFamily.DEBIT_NOTE}])
def test_pilot_rejects_other_series_and_families(
    rig: SigningTestRig, change: dict[str, str]
) -> None:
    debit = {**NOTE, "modifiedDocumentId": "0" * 26}
    content = {**(debit if "documentType" in change else PAYLOAD), **change}
    with pilot_api_role():
        correction = _submit_correction(rig, "0" * 26, "crossed", content)
    assert (correction.status_code, json.loads(correction.body)["code"]) == (
        403,
        "INSUFFICIENT_SCOPE",
    )
    assert _post_note(rig, ptoEmi="002").status_code == 403
