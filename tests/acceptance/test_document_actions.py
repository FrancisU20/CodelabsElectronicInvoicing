import json
from collections.abc import Mapping
from datetime import timedelta
from unittest.mock import patch

import pytest

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_worker import DeliveryWorker
from invoicing.application.delivery.guarded_email_sender import GuardedEmailSender
from invoicing.application.document_actions.action_admission import ActionAdmission
from invoicing.application.document_actions.cancellation_state import (
    CANCELLATION_STATE,
    CancellationState,
)
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.document_action_handler import DocumentActionHandler
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.m2m_route import CANCELLATIONS, REDELIVERIES, M2mRoute
from invoicing.ports.services.certificate_material import CertificateMaterial
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation
from tests.acceptance.test_credit_note import (
    CREDIT_SCOPE,
    _authorized_invoice,
    _delivery_source,
    _intent_for,
    _post_note,
)
from tests.acceptance.test_delivery_guards import GuardRig
from tests.acceptance.test_delivery_safety import RECIPIENT
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_sign_invoice import PAYLOAD, SigningTestRig
from tests.acceptance.test_sign_invoice import identity as identity
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_queue import MemoryQueue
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


@pytest.mark.arch("§6")
def test_cancellation_rejects_a_final_consumer_invoice(
    identity: tuple[CertificateMaterial, str],
) -> None:
    rig = SigningTestRig(identity)
    document = _authorized_invoice(rig)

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


def _invoice(rig: SigningTestRig, *, recipient: str | None = None) -> str:
    fields = {**IDENTIFIED, **({"deliveryEmail": recipient} if recipient else {})}
    with patch.dict(PAYLOAD, fields):
        return _authorized_invoice(rig)


def _post(
    rig: SigningTestRig,
    document: str,
    action: str,
    payload: Mapping[str, JsonValue],
    *,
    transport: str = "integration-request",
) -> HttpResponse:
    service = ActionAdmission(
        rig.series.state, rig.series.objects, rig.series.clock, MemoryFaultInjector()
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
