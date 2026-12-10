from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone

import pytest

from invoicing.ports.messaging.intent_message import IntentMessage
from invoicing.ports.messaging.queue import Queue
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.services.authorization_status import AuthorizationStatus
from invoicing.ports.services.control_params import ControlParams
from invoicing.ports.services.control_unavailable import ControlUnavailable
from invoicing.ports.services.email_control import EmailControl
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.services.environment_mismatch import EnvironmentMismatch
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.ingress_mode import IngressMode
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.signing_request import SigningRequest
from invoicing.ports.services.sri_authorization import SriAuthorization
from invoicing.ports.services.sri_reception import SriReception
from tests.contracts.conftest import (
    ClockFactory,
    EmailFactory,
    FaultInjectorFactory,
    SignerFactory,
    SriFactory,
)


@pytest.mark.arch("§3")
@pytest.mark.arch("§7.1")
def test_queue_publish_preserves_repeated_intent_references(
    queue_harness: tuple[Queue, Callable[[], tuple[IntentMessage, ...]]],
) -> None:
    queue, messages = queue_harness
    first = IntentMessage("issuer-a", "intent-a", "doc-a")
    second = IntentMessage("issuer-b", "intent-b", "doc-b")

    queue.publish(first)
    queue.publish(second)
    queue.publish(first)

    assert Counter(messages()) == Counter({first: 2, second: 1})


@pytest.mark.arch("§10.4")
def test_read_email_control_returns_current_parameter_or_fails_closed(
    control_harness: tuple[ControlParams, Callable[[EmailControl | None], None]],
) -> None:
    control, configure = control_harness
    paused = EmailControl(EmailControlMode.PAUSED_RESTORE, False, False, 7, IngressMode.S3_ONLY)
    configure(paused)

    assert control.read_email_control() == paused
    configure(None)
    with pytest.raises(ControlUnavailable):
        control.read_email_control()


@pytest.mark.arch("§1.1")
@pytest.mark.arch("§5.1")
def test_sri_client_rejects_other_environment_and_preserves_distinct_outcomes(
    sri_factory: SriFactory,
) -> None:
    environment = FiscalEnvironment.CERTIFICATION
    signed_xml = b"<synthetic-invoice/>"
    access_key = "0912202601000000000000110020030000001231234567811"
    pre_send = SriReception(ReceptionStatus.PRE_SEND_FAILURE)
    pending = SriAuthorization(AuthorizationStatus.NOT_FOUND)
    client = sri_factory(environment, ((signed_xml, pre_send),), ((access_key, pending),))

    with pytest.raises(EnvironmentMismatch):
        client.receive(FiscalEnvironment.PRODUCTION, signed_xml)
    with pytest.raises(EnvironmentMismatch):
        client.authorize(FiscalEnvironment.PRODUCTION, access_key)

    assert client.receive(environment, signed_xml) == pre_send
    assert client.authorize(environment, access_key) == pending


@pytest.mark.arch("§5.1")
def test_sri_client_receive_preserves_every_returned_code_and_response(
    sri_factory: SriFactory,
) -> None:
    environment = FiscalEnvironment.CERTIFICATION
    signed_xml = b"<synthetic-invoice/>"
    returned = SriReception(ReceptionStatus.RETURNED, ("43", "70"), b"<respuestaSolicitud/>")
    client = sri_factory(environment, ((signed_xml, returned),), ())

    assert client.receive(environment, signed_xml) == returned


@pytest.mark.arch("§10.1")
def test_email_sender_send_preserves_uncertain_attempt(email_factory: EmailFactory) -> None:
    request = EmailSendRequest(
        "delivery-attempt",
        "buyer@example.invalid",
        (ObjectRef("delivered/synthetic", "version-fixture"),),
    )
    uncertain = EmailSendResult(EmailSendStatus.UNCERTAIN)
    sender = email_factory(((request, uncertain),))

    assert sender.send(request) == uncertain


@pytest.mark.arch("§9")
def test_xml_signer_sign_returns_bytes_for_bound_request(signer_factory: SignerFactory) -> None:
    request = SigningRequest(
        "document-1",
        "issuer-1",
        FiscalEnvironment.CERTIFICATION,
        b"<invoice/>",
        revision=1,
    )
    signature = b"<signed-invoice/>"
    signer = signer_factory(((request, signature),))

    assert signer.sign(request) == signature


@pytest.mark.arch("§2.2")
def test_clock_now_exposes_utc_and_advances_without_waiting(clock_factory: ClockFactory) -> None:
    initial = datetime(2026, 12, 9, 12, tzinfo=timezone(timedelta(hours=-5)))
    clock, advance = clock_factory(initial)
    advance(timedelta(seconds=5))

    assert clock.now() == datetime(2026, 12, 9, 17, 0, 5, tzinfo=UTC)
    assert clock.now().utcoffset() == timedelta(0)


@pytest.mark.arch("§7.2")
def test_fault_injector_hit_raises_once_at_armed_point(
    fault_injector_factory: FaultInjectorFactory,
) -> None:
    target = FaultPoint("before-dispatch")
    injector = fault_injector_factory(frozenset({target}))

    injector.hit(FaultPoint("before-claim"))
    with pytest.raises(InjectedFault):
        injector.hit(target)
    injector.hit(target)
