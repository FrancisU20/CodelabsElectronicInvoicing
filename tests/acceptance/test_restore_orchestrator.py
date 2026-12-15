from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from invoicing.adapters.s3.evidence_buckets import EvidenceBuckets
from invoicing.application.restore.freeze_proof import FreezeProof
from invoicing.application.restore.restore_orchestrator import RestoreOrchestrator
from invoicing.application.restore.restore_run import RestoreRun
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.ports.services.email_control import EmailControl
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.ingress_mode import IngressMode
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_control_params import MemoryControlParams
from tests.fakes.memory_object_store import MemoryObjectStore

pytestmark = pytest.mark.arch("§7.4 §10.4")
POINT = datetime(2026, 1, 1, tzinfo=UTC)
RUN = RestoreRun(UUID(int=1), FiscalEnvironment.CERTIFICATION, POINT, 3)
CONTROL = EmailControl(EmailControlMode.PAUSED_RESTORE, False, False, 3, IngressMode.S3_ONLY)
PROOF = FreezeProof(POINT, True, True, True, True, True)
APPROVAL = "a" * 64


def test_freeze_requires_pause_cache_drain_and_manual_evidence() -> None:
    clock = MemoryClock(POINT)
    controls = MemoryControlParams(CONTROL)
    objects = MemoryObjectStore()
    worker = RestoreOrchestrator(RUN, objects, controls, clock)
    with pytest.raises(ValueError, match="cache drain"):
        worker.freeze(PROOF, APPROVAL)
    clock.advance(timedelta(seconds=10))
    with pytest.raises(ValueError, match="Incomplete freeze"):
        worker.freeze(replace(PROOF, workers_rotated=False), APPROVAL)
    with pytest.raises(ValueError, match="manual"):
        worker.freeze(PROOF, "")
    with pytest.raises(ValueError, match="prerequisites"):
        worker.execute(RestoreStep.TABLE, lambda: pytest.fail("Unexpected table restore"))
    worker.freeze(PROOF, APPROVAL)
    worker.freeze(PROOF, APPROVAL)
    assert objects.get(RUN.prefix + "freeze/completed.json")
    assert EvidenceBuckets("journal", "fiscal").select(RUN.prefix) == "journal"
    controls.replace_email_control(replace(CONTROL, mode=EmailControlMode.OPEN))
    with pytest.raises(ValueError, match="pause"):
        worker.execute(RestoreStep.TABLE, lambda: pytest.fail("Unpaused restore"))


@pytest.mark.parametrize(
    "control",
    [
        replace(CONTROL, ingress_generation=4),
        replace(CONTROL, ingress_mode=IngressMode.S3_THEN_TABLE),
    ],
)
def test_restore_freeze_rejects_an_unsafe_ingress(control: EmailControl) -> None:
    worker = RestoreOrchestrator(
        RUN,
        MemoryObjectStore(),
        MemoryControlParams(control),
        MemoryClock(POINT + timedelta(minutes=1)),
    )
    with pytest.raises(ValueError, match="pause"):
        worker.freeze(PROOF, APPROVAL)


def test_restore_resumes_after_an_interruption_without_repeating_completed_steps() -> None:
    clock = MemoryClock(POINT + timedelta(minutes=1))
    controls = MemoryControlParams(CONTROL)
    objects = MemoryObjectStore()
    worker = RestoreOrchestrator(RUN, objects, controls, clock)
    worker.freeze(PROOF, APPROVAL)
    worker.execute(RestoreStep.INVENTORY, lambda: 3)

    def interrupted() -> int:
        raise TimeoutError

    with pytest.raises(TimeoutError):
        worker.execute(RestoreStep.TABLE, interrupted)
    start = objects.get(RUN.prefix + "table/started.json")
    assert start and not objects.get(RUN.prefix + "table/completed.json")
    resumed = RestoreOrchestrator(RUN, objects, controls, clock)
    assert resumed.execute(RestoreStep.INVENTORY, lambda: pytest.fail("Repeated inventory")) == 3
    assert resumed.execute(RestoreStep.TABLE, lambda: 1) == 1
    assert objects.get(RUN.prefix + "table/started.json") == start
    with pytest.raises(ValueError, match="prerequisites"):
        resumed.execute(RestoreStep.ADMISSIONS, lambda: 0)
    with pytest.raises(ValueError, match="manual"):
        resumed.execute(RestoreStep.VALIDATE, lambda: 1)
    resumed.execute(RestoreStep.VALIDATE, lambda: 1, approval_digest=APPROVAL)
    assert resumed.execute(RestoreStep.ADMISSIONS, lambda: 3) == 3
    changed = RestoreOrchestrator(
        replace(RUN, point=POINT - timedelta(days=1)), objects, controls, clock
    )
    with pytest.raises(ValueError, match="Conflicting"):
        changed.execute(RestoreStep.TABLE, lambda: 0)
