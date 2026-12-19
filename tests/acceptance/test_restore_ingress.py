from dataclasses import replace
from datetime import timedelta
from json import dumps, loads
from unittest.mock import Mock, patch

import pytest

from invoicing.adapters.email.ssm_email_control import SsmEmailControl
from invoicing.application.delivery.email_event import EmailEvent
from invoicing.application.delivery.email_ingress import EmailIngress
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.guarded_email_sender import GuardedEmailSender
from invoicing.application.delivery.suppression_replay import SuppressionReplay
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.application.restore.ingress_cutover import IngressCutover
from invoicing.application.restore.restore_orchestrator import RestoreOrchestrator
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.application.restore.table_restore import TableRestore
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.ulid import encode_ulid
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.services.control_unavailable import ControlUnavailable
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.ingress_mode import IngressMode
from tests.acceptance.test_restore_orchestrator import APPROVAL, CONTROL, POINT, PROOF, RUN
from tests.acceptance.test_restore_table import SNAPSHOT, SOURCE
from tests.fakes.mail_controls import cipher, control
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_control_params import MemoryControlParams
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_table_recovery import MemoryTableRecovery

pytestmark = pytest.mark.arch("§7.4 §10.4 §17 P-12")
COMPLAINT = EmailEvent(
    RUN.environment,
    "issuer-test",
    encode_ulid(POINT, 1),
    encode_ulid(POINT, 0),
    "synthetic@example.test",
    DeliveryStatus.COMPLAINED,
    POINT,
)


class IngressRig:
    def __init__(self) -> None:
        self.clock = MemoryClock(POINT + timedelta(minutes=1))
        self.objects = MemoryObjectStore()
        self.controls = MemoryControlParams(CONTROL)
        self.tables = MemoryTableRecovery(SOURCE, (SNAPSHOT,), worker_generation=8)
        table = TableRestore(self.tables, SOURCE, RUN)
        self.cut = IngressCutover(table, cipher(), lambda name: name == table.destination)
        self.suppressions = SuppressionStore(self.tables.restored, self.cut.cipher)
        self.ingress = EmailIngress(
            RUN.environment,
            self.controls,
            self.objects,
            self.suppressions,
            MemoryFaultInjector(),
            clock=self.clock,
        )
        worker = self.worker()
        worker.freeze(PROOF, APPROVAL)
        worker.restore_table(table)
        worker.execute(RestoreStep.INVENTORY, lambda: 0)
        worker.validate_table(table, APPROVAL)
        steps = (
            RestoreStep.ADMISSIONS,
            RestoreStep.OWNERS,
            RestoreStep.REFERENCES,
            RestoreStep.SERIES,
            RestoreStep.DELIVERIES,
        )
        tuple(map(lambda step: worker.execute(step, lambda: 0), steps))

    def worker(self) -> RestoreOrchestrator:
        return RestoreOrchestrator(RUN, self.objects, self.controls, self.clock)

    def switch(self) -> None:
        with pytest.raises(ValueError, match="drain"):
            self.worker().cutover(self.cut)
        current = self.controls.read_email_control()
        assert current == replace(
            CONTROL, ingress_generation=4, ingress_mode=IngressMode.S3_THEN_TABLE
        )
        with pytest.raises(ValueError, match="prerequisites"):
            self.worker().execute(RestoreStep.CATCH_UP, lambda: 0)

    def blocked(self, brevo: bool) -> None:
        factory = Mock()
        guard = GuardedEmailSender(
            self.tables.restored,
            control(brevo=brevo, generation=4),
            self.suppressions,
            {EmailProvider.SES: factory, EmailProvider.BREVO: factory},
            dev=False,
            allowlist={COMPLAINT.issuer_id: frozenset({COMPLAINT.recipient})},
            environment=RUN.environment,
            clock=self.clock,
        )
        assert guard.select(COMPLAINT.issuer_id, COMPLAINT.recipient) == DeliveryStatus.SUPPRESSED
        factory.assert_not_called()


def test_cutover_applies_lower_ulid_persisted_after_seal_and_prior_generations() -> None:
    rig = IngressRig()
    rig.controls.replace_email_control(replace(CONTROL, ingress_generation=1))
    rig.ingress.receive(replace(COMPLAINT, event_id=encode_ulid(POINT, 3)))
    rig.controls.replace_email_control(CONTROL)
    rig.ingress.receive(replace(COMPLAINT, event_id=encode_ulid(POINT, 2)))
    put = rig.objects.put_if_absent

    def delayed(key: str, content: bytes) -> ObjectRef:
        if key.startswith("suppressions/"):
            rig.switch()
        return put(key, content)

    with patch.object(rig.objects, "put_if_absent", side_effect=delayed):
        rig.ingress.receive(COMPLAINT)
    rig.clock.advance(timedelta(seconds=89))
    with pytest.raises(ValueError, match="drain"):
        rig.worker().cutover(rig.cut)
    assert not rig.suppressions.blocked(COMPLAINT.issuer_id, COMPLAINT.recipient)
    rig.clock.advance(timedelta(seconds=1))
    with patch("invoicing.application.delivery.suppression_replay.REPLAY_PAGE_SIZE", 1):
        assert rig.worker().cutover(rig.cut) == 3
    assert rig.worker().cutover(rig.cut) == 3
    evidence = rig.objects.get(RUN.prefix + "cutover/c1.json")
    assert evidence and loads(evidence.content) == {"enumerated": 3, "applied": 3}
    fingerprint = rig.suppressions.fingerprint(COMPLAINT.recipient)
    assert all(
        rig.suppressions.applied(fingerprint, encode_ulid(POINT, number)) for number in (1, 2, 3)
    )
    assert not SuppressionStore(rig.tables.origin, rig.cut.cipher).blocked(
        COMPLAINT.issuer_id, COMPLAINT.recipient
    )
    rig.blocked(False)
    rig.blocked(True)


def test_complaint_after_sealed_count_blocks_both_providers_in_restored_table() -> None:
    rig = IngressRig()
    rig.switch()
    rig.clock.advance(timedelta(seconds=90))
    assert rig.worker().cutover(rig.cut) == 0
    rig.ingress.receive(COMPLAINT)
    assert rig.objects.list_prefix("suppressions/gen-4/", limit=1).objects
    assert rig.suppressions.applied(
        rig.suppressions.fingerprint(COMPLAINT.recipient), COMPLAINT.event_id
    )
    rig.blocked(False)
    rig.blocked(True)


def test_cutover_rejects_unverified_target_and_partial_suppression_replay() -> None:
    rig = IngressRig()
    worker = rig.worker()
    with pytest.raises(ValueError, match="destination"):
        worker.cutover(replace(rig.cut, verify_destination=lambda name: False))
    assert rig.controls.read_email_control() == CONTROL
    rig.ingress.receive(COMPLAINT)
    rig.switch()
    rig.clock.advance(timedelta(seconds=90))
    with (
        patch.object(SuppressionReplay, "apply", return_value=False),
        pytest.raises(ValueError, match="Incomplete C1"),
    ):
        worker.cutover(rig.cut)
    assert not rig.objects.get(RUN.prefix + "cutover/completed.json")
    current = rig.controls.read_email_control()
    rig.controls.replace_email_control(replace(current, mode=EmailControlMode.OPEN))
    with pytest.raises(ValueError, match="unpaused"):
        worker.cutover(rig.cut)
    rig.controls.replace_email_control(current)
    assert rig.worker().cutover(rig.cut) == 1


def test_ssm_transition_rechecks_current_value_and_requires_fresh_confirmation() -> None:
    client = Mock()
    clock = MemoryClock(POINT)
    controls = SsmEmailControl(client, "/invoicing/dev/email/control", clock)
    frozen = {
        "mode": "PAUSED_RESTORE",
        "ingressGeneration": 3,
        "ingressMode": "S3_ONLY",
        "ses": False,
        "brevo": False,
    }
    client.get_parameter.return_value = {"Parameter": {"Value": dumps(frozen)}}
    assert controls.read_email_control() == CONTROL
    target = replace(CONTROL, ingress_generation=4, ingress_mode=IngressMode.S3_THEN_TABLE)
    client.get_parameter.return_value = {"Parameter": {"Value": dumps({**frozen, "mode": "OPEN"})}}
    with pytest.raises(ControlUnavailable):
        controls.transition_email_control(CONTROL, target)
    client.put_parameter.assert_not_called()
    client.get_parameter.return_value = {"Parameter": {"Value": dumps(frozen)}}
    with pytest.raises(ControlUnavailable):
        controls.transition_email_control(CONTROL, target)
    assert loads(client.put_parameter.call_args.kwargs["Value"]) == {
        **frozen,
        "ingressGeneration": 4,
        "ingressMode": "S3_THEN_TABLE",
    }
