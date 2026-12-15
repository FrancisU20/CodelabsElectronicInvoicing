import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

import pytest

from invoicing.application.admission.admission_records import (
    admission_state_key,
    document_header_key,
)
from invoicing.application.admission.admission_service import AFTER_COMMIT, AFTER_RESERVATION
from invoicing.application.admission.admission_state import ADMISSION_TIMEOUT
from invoicing.application.admission.credit_note_limit import RESERVED_CREDIT_CENTS
from invoicing.application.admission.credit_tax_bases import RESERVED_VAT_BASE
from invoicing.application.authorization.authorization_settings import AUTHORIZATION_OPERATION
from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_worker import DeliveryWorker
from invoicing.application.delivery.guarded_email_sender import GuardedEmailSender
from invoicing.application.document_actions.action_admission import ActionAdmission
from invoicing.application.document_actions.action_kind import ActionKind
from invoicing.application.document_actions.action_request import ActionRequest
from invoicing.application.document_actions.cancellation_state import (
    CANCELLATION_STATE,
    CancellationState,
)
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.handlers.document_action_handler import DocumentActionHandler
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.m2m_route import CANCELLATIONS, REDELIVERIES, M2mRoute
from invoicing.ports.services.certificate_material import CertificateMaterial
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation
from tests.acceptance.test_authorization_poller import _start
from tests.acceptance.test_credit_note import (
    CREDIT_SCOPE,
    _delivery_source,
    _intent_for,
    _post_note,
    _process_fiscal,
)
from tests.acceptance.test_delivery_guards import GuardRig
from tests.acceptance.test_delivery_safety import RECIPIENT
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_series_turn import CUT, SERIES
from tests.acceptance.test_sign_invoice import PAYLOAD, SigningTestRig
from tests.acceptance.test_sign_invoice import identity as identity
from tests.fakes.authorized_document import authorizer as _authorizer
from tests.fakes.authorized_document import entry as _entry
from tests.fakes.authorized_document import poller as _poller
from tests.fakes.authorized_document import ready as _ready
from tests.fakes.authorized_document import signed_xml as _signed_xml
from tests.fakes.authorized_document import soap as _soap
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_queue import MemoryQueue
from tests.fakes.soap_receiver import reception_sequence
from tests.integration.acceptance_stores import AcceptanceStores

IDENTIFIED: dict[str, JsonValue] = {
    "tipoIdentificacionComprador": "06",
    "identificacionComprador": "TEST-CUSTOMER",
    "razonSocialComprador": "CLIENTE SINTETICO",
}
CANCEL = {"cancellationRef": "cancel-demo"}
REDELIVER = {"deliveryRequestId": "deliver-demo"}


@pytest.mark.arch("§4.1 §6.2 P-09")
@pytest.mark.parametrize(("route", "payload"), [(CANCELLATIONS, CANCEL), (REDELIVERIES, REDELIVER)])
def test_document_action_replays_after_thirty_days_with_same_and_new_transport_keys(
    identity: tuple[CertificateMaterial, str], route: str, payload: Mapping[str, JsonValue]
) -> None:
    rig = SigningTestRig(identity)
    document = _invoice(rig)
    initial = _post(rig, document, route, payload)
    rig.series.clock.advance(timedelta(days=31))

    same = _post(rig, document, route, payload)
    changed_key = _post(rig, document, route, payload, transport="another-key")

    assert initial.status_code == same.status_code == changed_key.status_code == 202
    assert same.headers["Idempotent-Replay"] == changed_key.headers["Idempotent-Replay"] == "true"
    assert json.loads(initial.body)["revision"] == json.loads(changed_key.body)["revision"] == 1


@pytest.mark.arch("§6 §10.5")
def test_cancellation_keeps_authorization_and_records_the_confirmed_result(
    identity: tuple[CertificateMaterial, str],
) -> None:
    delivery = GuardRig()
    rig = SigningTestRig(identity, AcceptanceStores(delivery.state, delivery.objects))
    document = _invoice(rig, recipient=RECIPIENT)
    started = _post(rig, document, CANCELLATIONS, CANCEL)
    header = document_header_key(document)
    assert (
        started.status_code == 202 and json.loads(started.body)["nominalDeadline"] == "2027-01-07"
    )
    assert rig.series.attributes(header)[CANCELLATION_STATE] == CancellationState.REQUESTED

    confirmed = {**CANCEL, "outcome": CancellationState.CONFIRMED, "evidenceRef": "portal-0001"}
    result = _post(rig, document, CANCELLATIONS, confirmed, transport="portal-result")
    changed = _post(
        rig,
        document,
        CANCELLATIONS,
        {**confirmed, "evidenceRef": "portal-0002"},
        transport="changed-portal-result",
    )
    assert result.status_code == 202
    assert (changed.status_code, json.loads(changed.body)["code"]) == (409, "BUSINESS_KEY_CONFLICT")
    assert rig.series.attributes(header)[CANCELLATION_STATE] == CancellationState.CONFIRMED
    assert rig.series.attributes(header)["fiscalStatus"] == FiscalStatus.AUTHORIZED
    worker, outbox = _worker(rig, delivery)
    intent = _intent_for(rig, document, DeliveryOperation.CANCELLATION)
    assert outbox.publish_pending(intent, SCOPE.environment)
    assert (
        worker.process(intent, SCOPE.environment, 1, DeliveryOperation.CANCELLATION)
        is OutboxEffectOutcome.APPLIED
    )
    delivery.sender.send.assert_called_once()
    request = delivery.sender.send.call_args.args[0]
    assert request.attachments == ()
    assert request.content.subject == "Anulación de comprobante confirmada"


@pytest.mark.arch("§4.1 §6.2 §10.5")
def test_confirmed_credit_note_cancellation_releases_the_invoice_balance_once(
    identity: tuple[CertificateMaterial, str],
) -> None:
    rig = SigningTestRig(identity)
    invoice = _invoice(rig)
    note = _authorized_note(rig, invoice)
    invoice_key = document_header_key(invoice)
    vat_key = f"{RESERVED_VAT_BASE}4#15"
    before = rig.series.attributes(invoice_key)
    assert before[RESERVED_CREDIT_CENTS] == 115
    assert before[vat_key] == 100
    assert _post(rig, note, CANCELLATIONS, CANCEL).status_code == 202
    confirmed = {**CANCEL, "outcome": CancellationState.CONFIRMED, "evidenceRef": "portal-demo"}

    result = _post(rig, note, CANCELLATIONS, confirmed, transport="confirm-note")
    assert result.status_code == 202
    released = rig.series.attributes(invoice_key)
    assert released[RESERVED_CREDIT_CENTS] == 0
    assert released[vat_key] == 0

    replay = _post(rig, note, CANCELLATIONS, confirmed, transport="replay-confirmation")
    assert replay.status_code == 202 and replay.headers["Idempotent-Replay"] == "true"
    after = rig.series.attributes(invoice_key)
    assert after[RESERVED_CREDIT_CENTS] == 0
    assert after[vat_key] == 0
    assert _post(rig, invoice, CANCELLATIONS, CANCEL, transport="cancel-invoice").status_code == 202


@pytest.mark.arch("§6 §6.2")
def test_second_cancellation_reference_is_rejected_when_a_case_is_already_recorded(
    identity: tuple[CertificateMaterial, str],
) -> None:
    rig = SigningTestRig(identity)
    invoice = _invoice(rig)
    assert _post(rig, invoice, CANCELLATIONS, CANCEL).status_code == 202

    rejected = _post(
        rig, invoice, CANCELLATIONS, {"cancellationRef": "second-case"}, transport="second-case"
    )

    assert (rejected.status_code, json.loads(rejected.body)["code"]) == (
        422,
        "CANCELLATION_ALREADY_RECORDED",
    )


@pytest.mark.arch("§6")
def test_cancellation_rejects_a_final_consumer_invoice(
    identity: tuple[CertificateMaterial, str],
) -> None:
    rig = SigningTestRig(identity)
    document = _invoice(rig, final_consumer=True)

    rejected = _post(rig, document, CANCELLATIONS, CANCEL)

    assert (rejected.status_code, json.loads(rejected.body)["code"]) == (
        422,
        "DOCUMENT_NOT_CANCELLABLE",
    )


@pytest.mark.arch("§4.1 §6.2")
@pytest.mark.parametrize("credit_wins", [True, False])
def test_credit_note_and_cancellation_cannot_reserve_the_same_invoice(
    identity: tuple[CertificateMaterial, str], monkeypatch: pytest.MonkeyPatch, credit_wins: bool
) -> None:
    rig = SigningTestRig(identity)
    document = _invoice(rig)
    state = rig.series.state
    transact = state.transact
    first: list[HttpResponse] = []

    def credit() -> HttpResponse:
        return _post_note(rig, document, transport_key=CREDIT_SCOPE, **IDENTIFIED)

    def cancellation() -> HttpResponse:
        return _post(rig, document, CANCELLATIONS, CANCEL)

    def interleave(operations: tuple[StateOperation, ...]) -> None:
        if any(
            isinstance(operation, StatePatch) and operation.key == document_header_key(document)
            for operation in operations
        ):
            monkeypatch.setattr(state, "transact", transact)
            first.append(credit() if credit_wins else cancellation())
        transact(operations)

    monkeypatch.setattr(state, "transact", interleave)
    rejected = cancellation() if credit_wins else credit()

    assert [response.status_code for response in first] == [202]
    expected = (
        "DOCUMENT_HAS_CREDIT_NOTES" if credit_wins else "MODIFIED_DOCUMENT_CANCELLATION_PENDING"
    )
    assert (rejected.status_code, json.loads(rejected.body)["code"]) == (422, expected)


@pytest.mark.arch("§10.5 P-03")
@pytest.mark.parametrize("reply_status", [EmailSendStatus.ACCEPTED, EmailSendStatus.UNCERTAIN])
def test_redelivery_uses_the_pinned_authorized_revision_and_sends_once(
    identity: tuple[CertificateMaterial, str],
    reply_status: EmailSendStatus,
) -> None:
    delivery = GuardRig()
    rig = SigningTestRig(identity, AcceptanceStores(delivery.state, delivery.objects))
    document = _invoice(rig, recipient=RECIPIENT)
    delivery.sender.send.return_value = EmailSendResult(reply_status, "synthetic")
    accepted = _post(rig, document, REDELIVERIES, REDELIVER)
    assert accepted.status_code == 202
    worker, outbox = _worker(rig, delivery)
    intent = _intent_for(rig, document, DeliveryOperation.REDELIVERY)
    assert outbox.publish_pending(intent, SCOPE.environment)

    assert (
        worker.process(intent, SCOPE.environment, 1, DeliveryOperation.REDELIVERY)
        is OutboxEffectOutcome.APPLIED
    )
    assert (
        worker.process(intent, SCOPE.environment, 1, DeliveryOperation.REDELIVERY)
        is OutboxEffectOutcome.ALREADY_DONE
    )
    delivery.sender.send.assert_called_once()
    source_key = (
        f"deliveries/{SCOPE.environment}/{document}/delivery_redelivery-deliver-demo/request.json"
    )
    record = delivery.objects.get(source_key)
    assert record is not None and json.loads(record.content)["revision"] == 1


@pytest.mark.arch("§4.1 §7.1")
@pytest.mark.parametrize(("point", "committed"), [(AFTER_RESERVATION, False), (AFTER_COMMIT, True)])
def test_cancellation_reconciler_activates_committed_or_unlocks_abandoned_request(
    identity: tuple[CertificateMaterial, str], point: FaultPoint, committed: bool
) -> None:
    rig = SigningTestRig(identity)
    document = _invoice(rig)
    series = rig.series
    service = ActionAdmission(
        series.state,
        series.objects,
        series.clock,
        MemoryFaultInjector(frozenset({point})),
        observer=series.observer,
    )
    request = ActionRequest.read(
        SCOPE, document, ActionKind.CANCELLATION, "transport", {"cancellationRef": "cancel-demo"}
    )
    with pytest.raises(InjectedFault):
        service.admit(request)
    assert CANCELLATION_STATE not in series.attributes(document_header_key(document))
    series.clock.advance(ADMISSION_TIMEOUT + timedelta(seconds=1))

    key = admission_state_key(request.admission_key)
    assert service.reconcile(key, SCOPE.environment)
    assert not service.reconcile(key, SCOPE.environment)
    header = series.attributes(document_header_key(document))
    assert "cancellationReservation" not in header
    assert header.get(CANCELLATION_STATE) == (CancellationState.REQUESTED if committed else None)


def _invoice(
    rig: SigningTestRig, *, recipient: str | None = None, final_consumer: bool = False
) -> str:
    buyer = {} if final_consumer else IDENTIFIED
    fields = {**buyer, **({"deliveryEmail": recipient} if recipient else {})}
    with patch.dict(PAYLOAD, fields):
        document, intent, reception_sequence = _start(rig, received=True)
    _authorize(rig, document, intent)
    rig.patch_profile(StateChanges(assign={"creditNoteEnabled": True}))
    return document


def _authorized_note(rig: SigningTestRig, invoice: str) -> str:
    credit_series = replace(SERIES, document_type=DocumentFamily.CREDIT_NOTE)
    rig.series.initializer.execute(credit_series, CUT)
    reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    answer = _post_note(rig, invoice, transport_key=CREDIT_SCOPE, **IDENTIFIED)
    assert answer.status_code == 202
    note = json.loads(answer.body)["id"]
    assert isinstance(note, str)
    _process_fiscal(rig, _pending_intent(rig, note, INVOICE_OPERATION))
    _process_fiscal(rig, _pending_intent(rig, note, INVOICE_OPERATION))
    _process_fiscal(rig, _pending_intent(rig, note, INVOICE_OPERATION))
    _authorize(rig, note, _pending_intent(rig, note, AUTHORIZATION_OPERATION))
    assert (
        rig.series.attributes(document_header_key(note))["fiscalStatus"] == FiscalStatus.AUTHORIZED
    )
    return note


def _pending_intent(rig: SigningTestRig, document: str, operation: str) -> StateKey:
    return next(
        key
        for key in rig.series.intents(document)
        if rig.series.attributes(key)["operation"] == operation
        and rig.series.attributes(key)["state"] == IntentStatus.PENDING
    )


def _authorize(rig: SigningTestRig, document: str, intent: StateKey) -> None:
    signed = _signed_xml(rig, document)
    authority = _authorizer(_soap(rig.access_key(document), _entry(signed)))
    _ready(rig, intent)
    assert (
        _poller(rig, authority).process(intent, SCOPE.environment, 1) is OutboxEffectOutcome.APPLIED
    )


def _post(
    rig: SigningTestRig,
    document: str,
    action: str,
    payload: Mapping[str, JsonValue],
    *,
    transport: str = "integration-request",
) -> HttpResponse:
    service = ActionAdmission(
        rig.series.state,
        rig.series.objects,
        rig.series.clock,
        MemoryFaultInjector(),
        observer=rig.series.observer,
    )
    request = HttpRequest(
        "POST",
        f"/v1/documents/{document}/{action}",
        {"Idempotency-Key": transport},
        json.dumps(dict(payload)),
    )
    route = M2mRoute.match("POST", request.path)
    assert route is not None
    return DocumentActionHandler(service).handle(SCOPE, route, request)


def _worker(rig: SigningTestRig, delivery: GuardRig) -> tuple[DeliveryWorker, OutboxPublisher]:
    guard = GuardedEmailSender(
        delivery.state,
        delivery.control,
        delivery.suppressions,
        delivery.factories,
        dev=False,
        allowlist={SCOPE.issuer_id: frozenset({RECIPIENT})},
        environment=SCOPE.environment,
        clock=delivery.clock,
    )
    outbox = OutboxPublisher(
        delivery.state,
        MemoryQueue(),
        delivery.clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=delivery.observer,
        delivery_queue=MemoryQueue(),
    )
    notice = DeliverNotice(
        delivery.journal,
        guard,
        delivery.clock,
        delivery.observer,
        store=delivery.state,
        attempts=delivery.index,
    )
    return DeliveryWorker(
        outbox, _delivery_source(rig), delivery.journal, notice, delivery.clock
    ), outbox
