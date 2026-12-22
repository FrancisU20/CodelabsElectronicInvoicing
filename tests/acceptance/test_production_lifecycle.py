import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import timedelta

import pytest

from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_service import AdmissionService
from invoicing.application.admission.family_gate import FAMILY_GATES
from invoicing.application.batches.batch_capacity_cutover import BatchCapacityCutover
from invoicing.application.document_actions.cancellation_state import (
    CANCELLATION_STATE,
    CancellationState,
)
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.handlers.m2m_route import (
    BATCHES,
    CANCELLATIONS,
    DEBIT_NOTE,
    PURCHASE_SETTLEMENT,
    REDELIVERIES,
    WAYBILL,
    WITHHOLDING,
)
from invoicing.ports.services.certificate_material import CertificateMaterial
from invoicing.ports.state.state_changes import StateChanges
from tests.acceptance.test_batch_capacity_cutover import GROUPS
from tests.acceptance.test_credit_note import _authorized_invoice, _post_note
from tests.acceptance.test_debit_note import NOTE
from tests.acceptance.test_document_actions import CANCEL, REDELIVER, _authorized_note, _post
from tests.acceptance.test_document_actions import _invoice as _identified_invoice
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_invoice_correction import _correct, _returned, _submit_correction
from tests.acceptance.test_purchase_settlement import SETTLEMENT
from tests.acceptance.test_remission_guide import GUIDE
from tests.acceptance.test_series_turn import CUT, SERIES
from tests.acceptance.test_sign_invoice import PAYLOAD, SigningTestRig
from tests.acceptance.test_sign_invoice import identity as identity
from tests.acceptance.test_withholding_schema import PAYLOAD as RETENTION
from tests.acceptance.test_withholding_schema import _object
from tests.fakes.memory_fault_injector import MemoryFaultInjector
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


@pytest.mark.arch("§2 §9")
@pytest.mark.parametrize(
    ("route", "content"),
    [
        (PURCHASE_SETTLEMENT, SETTLEMENT),
        (DEBIT_NOTE, NOTE),
        (WAYBILL, GUIDE),
        (WITHHOLDING, RETENTION),
    ],
)
def test_pilot_role_admits_every_other_family(
    rig: SigningTestRig, route: str, content: dict[str, JsonValue]
) -> None:
    source = {"modifiedDocumentId": _authorized_invoice(rig)} if route == DEBIT_NOTE else {}
    family = DocumentFamily(str(content["documentType"]))
    rig.series.clock.advance(timedelta(hours=6))
    rig.patch_profile(StateChanges(assign={FAMILY_GATES[family][0]: True}))
    rig.series.initializer.execute(replace(SERIES, document_type=family), CUT)
    with pilot_api_role():
        admitted = _submit(rig, route, {**content, **source})
        foreign = _submit(rig, route, {**content, **source, "ptoEmi": "002"}, "foreign")
    assert (admitted.status_code, foreign.status_code) == (202, 403)


@pytest.mark.arch("§7.2")
def test_late_date_is_rejected_without_taking_the_number(rig: SigningTestRig) -> None:
    rig.patch_profile(StateChanges(assign={FAMILY_GATES[DocumentFamily.REMISSION_GUIDE][0]: True}))
    rig.series.initializer.execute(
        replace(SERIES, document_type=DocumentFamily.REMISSION_GUIDE), CUT
    )
    rig.series.clock.advance(timedelta(hours=6))
    late = _submit(rig, WAYBILL, {**GUIDE, "fechaEmision": "09/12/2026"}, "late")
    assert (late.status_code, json.loads(late.body)["code"]) == (422, "DATE_ORDER_VIOLATION")
    assert _submit(rig, WAYBILL, GUIDE).status_code == 202


@pytest.mark.arch("§4.1 §8 §9")
def test_pilot_role_admits_only_inline_batches_of_its_series(rig: SigningTestRig) -> None:
    state = rig.series.state
    state.isolate_bulk, state.bulk_groups = True, GROUPS
    cutover = BatchCapacityCutover(
        state, AdmissionJournal(rig.series.objects), SCOPE.target, rig.series.clock
    )
    state.transact((cutover.seed(),))
    state.transact((cutover.activate(row_limit=2, batch_limit=1),))
    row = {**PAYLOAD, "externalId": "batch-row"}
    foreign = {**row, "externalId": "foreign-row", "ptoEmi": "002"}
    batch = {"documentType": DocumentFamily.INVOICE, "batchExternalId": "daily"}
    with pilot_api_role():
        mixed = _submit(rig, BATCHES, {**batch, "rows": [row, foreign]}, "mixed")
        upload = _submit(rig, BATCHES, {**batch, "uploadId": "one", "versionId": "two"}, "upload")
        admitted = _submit(rig, BATCHES, {**batch, "rows": [row]})
    assert (mixed.status_code, upload.status_code, admitted.status_code) == (403, 403, 202)


@pytest.mark.arch("§9")
def test_pilot_rejects_other_series(rig: SigningTestRig) -> None:
    with pilot_api_role():
        correction = _submit_correction(rig, "0" * 26, "crossed", {**PAYLOAD, "ptoEmi": "002"})
    assert (correction.status_code, json.loads(correction.body)["code"]) == (
        403,
        "INSUFFICIENT_SCOPE",
    )
    assert _post_note(rig, ptoEmi="002").status_code == 403


def _submit(
    rig: SigningTestRig, route: str, content: Mapping[str, object], transport: str = "pilot"
) -> HttpResponse:
    path = f"/v1/issuers/{SCOPE.issuer_id}/{route}"
    request = HttpRequest("POST", path, {"Idempotency-Key": transport}, json.dumps(content))
    service = AdmissionService(
        rig.series.objects,
        rig.series.state,
        rig.series.clock,
        MemoryFaultInjector(),
        observer=rig.series.observer,
    )
    return InvoiceHandler(service, _object, pilot_series="001-001").handle(SCOPE, request)
