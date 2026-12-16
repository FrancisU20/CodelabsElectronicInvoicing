import json
from datetime import timedelta

import pytest

from invoicing.application.admission.admission_journal import admission_prefix
from invoicing.application.admission.admission_records import batch_header_key, document_header_key
from invoicing.application.admission.admission_service import AFTER_ANCHOR
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.document_actions.action_admission import ActionAdmission
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.dispatch.correction_class import CorrectionClass
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.document_action_handler import DocumentActionHandler
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.handlers.m2m_route import CORRECTIONS, REDELIVERIES, M2mRoute
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_batch_rows import materialize
from tests.acceptance.test_invoice_admission import BODY, SCOPE, _intents, _validate_invoice
from tests.fakes.import_rig import ImportRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector

pytestmark = pytest.mark.arch("§4.1 §7.5 §9 §10.5")


def _source(rig: ImportRig, route: str, batch: bool) -> str:
    request = InvoiceRequest.from_payload(SCOPE, "original", json.loads(BODY))
    if batch:
        materialize(rig)
        identifier = row_document_id(rig.batch_id, 1)
    else:
        identifier = rig.service().admit(request).document_id
    status = FiscalStatus.NOT_AUTHORIZED if route == CORRECTIONS else FiscalStatus.AUTHORIZED
    fields = StateChanges(
        assign={
            "fiscalStatus": status,
            "correctionClass": CorrectionClass.CORRECTABLE,
            "accessKey": request.number.access_key("12345678"),
            "authorizedKey": "synthetic",
            "finalAt": rig.clock.now().isoformat(),
        }
    )
    profile = StateKey(f"ISSUER#{SCOPE.issuer_id}", f"PROFILE#{SCOPE.environment}")
    rig.store.transact(
        (
            StatePatch(document_header_key(identifier), fields),
            StatePut(StateItem(profile, {"correctionEnabled": True})),
        )
    )
    if batch:
        rig.clock.advance(timedelta(days=10))
        closing = StateChanges(assign={"closedAt": rig.clock.now().isoformat()})
        rig.store.transact((StatePatch(batch_header_key(rig.batch_id), closing),))
    return identifier


def _submit(
    rig: ImportRig,
    identifier: str,
    route: str,
    transport: str = "request",
    *,
    faults: tuple[FaultPoint, ...] = (),
) -> HttpResponse:
    payload = (
        {"correctionId": "change", "baseRevision": 1, "document": json.loads(BODY)}
        if route == CORRECTIONS
        else {"deliveryRequestId": "repeat"}
    )
    request = HttpRequest(
        "POST",
        f"/v1/documents/{identifier}/{route}",
        {"Idempotency-Key": transport},
        json.dumps(payload),
    )
    if route == CORRECTIONS:
        return InvoiceHandler(rig.service(*faults), _validate_invoice).correct(
            SCOPE, identifier, request
        )
    action = ActionAdmission(
        rig.store,
        rig.objects,
        rig.clock,
        MemoryFaultInjector(frozenset(faults)),
        observer=rig.observer,
    )
    matched = M2mRoute.match("POST", request.path)
    assert matched is not None
    return DocumentActionHandler(action).handle(SCOPE, matched, request)


@pytest.mark.parametrize("route", [CORRECTIONS, REDELIVERIES])
@pytest.mark.parametrize("batch", [True, False], ids=["row", "individual"])
@pytest.mark.parametrize(
    ("days", "status", "code"), [(89, 503, "UNAVAILABLE"), (90, 409, "SOURCE_PAYLOAD_EXPIRED")]
)
def test_source_payload_rejection_precedes_action_anchor(
    route: str, batch: bool, days: int, status: int, code: str
) -> None:
    rig = ImportRig()
    identifier = _source(rig, route, batch)
    source = rig.store.get_strong(document_header_key(identifier))
    assert source
    anchor = admission_prefix(SCOPE.target, str(source.attributes["admissionKey"]))
    if days < 90:
        rig.objects.mark_deleted(f"{anchor}/anchor.json")
    rig.clock.advance(timedelta(days=days))
    initial = _intents(rig.store, identifier)
    journal = rig.objects.list_prefix("admissions/", limit=20)
    rejected = _submit(rig, identifier, route)
    assert (rejected.status_code, json.loads(rejected.body).get("code")) == (status, code)
    assert _intents(rig.store, identifier) == initial
    assert rig.objects.list_prefix("admissions/", limit=20) == journal
    assert rig.observer.metrics.count("SourcePayloadUnavailable") == int(status == 503)


@pytest.mark.parametrize("route", [CORRECTIONS, REDELIVERIES])
@pytest.mark.parametrize("batch", [True, False], ids=["row", "individual"])
def test_source_payload_expiry_preserves_resolved_replay(route: str, batch: bool) -> None:
    rig = ImportRig()
    identifier = _source(rig, route, batch)
    rig.clock.advance(timedelta(days=89))
    accepted = _submit(rig, identifier, route)
    assert accepted.status_code == 202
    rig.clock.advance(timedelta(days=2))
    replay = _submit(rig, identifier, route, "another")
    assert replay.status_code == 202 and replay.headers["Idempotent-Replay"] == "true"
    assert replay.body == accepted.body


@pytest.mark.parametrize("route", [CORRECTIONS, REDELIVERIES])
def test_action_resumed_after_anchor_rechecks_source_window(route: str) -> None:
    rig = ImportRig()
    identifier = _source(rig, route, False)
    rig.clock.advance(timedelta(days=89))
    with pytest.raises(InjectedFault):
        _submit(rig, identifier, route, faults=(AFTER_ANCHOR,))
    rig.clock.advance(timedelta(days=1))
    rejected = _submit(rig, identifier, route)
    assert (
        rejected.status_code == 409
        and json.loads(rejected.body)["code"] == "SOURCE_PAYLOAD_EXPIRED"
    )
