from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from threading import Barrier
from unittest.mock import Mock, patch
from uuid import UUID

import pytest

from invoicing.application.restore.restore_orchestrator import RestoreOrchestrator
from invoicing.application.restore.table_restore import TableRestore
from tests.acceptance.test_restore_orchestrator import CONTROL, POINT, PROOF, RUN
from tests.acceptance.test_restore_table import SNAPSHOT
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_control_params import MemoryControlParams
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.memory_table_recovery import MemoryTableRecovery
from tools.recovery.approval import Approval
from tools.recovery.approval_ledger import ApprovalLedger
from tools.recovery.approval_status import ApprovalStatus
from tools.recovery.custody_inventory import CustodyInventory
from tools.recovery.gate import Gate
from tools.recovery.gate_execution import GateExecution
from tools.recovery.owner_custodian import OwnerCustodian
from tools.recovery.owner_signature import OwnerSignature

pytestmark = pytest.mark.arch("§7.4")
SOURCE = f"invoicing-rehearsal-restore-{UUID(int=2).hex}"
EVIDENCE = b"synthetic ERP inventory"
SIGNATURE = b"synthetic signature"


@pytest.fixture
def custodian() -> OwnerCustodian:
    clock = MemoryClock(POINT + timedelta(minutes=2))
    objects = MemoryObjectStore()
    worker = RestoreOrchestrator(RUN, objects, MemoryControlParams(CONTROL), clock)
    recovery = TableRestore(
        MemoryTableRecovery(SOURCE, (SNAPSHOT,), worker_generation=4), SOURCE, RUN
    )
    inventory = Mock(spec=CustodyInventory)
    reference = objects.put_if_absent(f"{RUN.prefix}approval/FREEZE.json", EVIDENCE)
    inventory.current.return_value = Approval(
        gate=Gate.FREEZE,
        authorization=UUID(int=3),
        run=RUN,
        revision="b" * 40,
        source_identity="c" * 64,
        destination_name_hash=sha256(recovery.destination.encode()).hexdigest(),
        worker_generation=4,
        ingress_generation=RUN.generation,
        issued=POINT,
        expires=POINT + timedelta(minutes=4),
        evidence_version=reference.version_id,
        evidence_hash=sha256(EVIDENCE).hexdigest(),
    )
    inventory.table_identity.side_effect = lambda table: "c" * 64 if table == SOURCE else "d" * 64
    inventory.read_current_email_control.return_value = CONTROL
    inventory.freeze_proof.return_value = PROOF
    return OwnerCustodian(
        Mock(spec=OwnerSignature),
        ApprovalLedger(MemoryStateStore()),
        GateExecution(worker, recovery, inventory),
        clock,
    )


def test_concurrent_approvals_execute_freeze_once(custodian: OwnerCustodian) -> None:
    approval = custodian.execution.inventory.current()
    worker = custodian.execution.worker
    barrier = Barrier(2, timeout=10)
    claim = ApprovalLedger.claim

    def race(ledger: ApprovalLedger, expected: Approval) -> ApprovalStatus | None:
        barrier.wait()
        return claim(ledger, expected)

    with (
        patch.object(ApprovalLedger, "claim", race),
        patch.object(worker, "freeze", wraps=worker.freeze) as freeze,
        ThreadPoolExecutor(2) as pool,
    ):
        futures = [pool.submit(custodian.consume, approval.manifest(), SIGNATURE) for _ in range(2)]
        statuses = [future.result() for future in futures]
    assert ApprovalStatus.COMPLETED in statuses
    freeze.assert_called_once_with(PROOF, approval.digest())
    assert custodian.ledger.status(approval) == ApprovalStatus.COMPLETED


def test_interrupted_completion_never_repeats_the_effect(custodian: OwnerCustodian) -> None:
    approval = custodian.execution.inventory.current()
    worker = custodian.execution.worker
    with (
        patch.object(ApprovalLedger, "complete", side_effect=TimeoutError),
        pytest.raises(TimeoutError),
    ):
        custodian.consume(approval.manifest(), SIGNATURE)
    assert worker.evidence.read("freeze/completed")
    with patch.object(worker, "freeze") as repeated:
        assert custodian.consume(approval.manifest(), SIGNATURE) == ApprovalStatus.STARTED
    repeated.assert_not_called()


@pytest.mark.parametrize("change", ["identifier", "gate", "run"])
def test_ledger_rejects_reusing_either_key(custodian: OwnerCustodian, change: str) -> None:
    approval = custodian.execution.inventory.current()
    assert custodian.ledger.claim(approval) is None
    alternatives = {
        "identifier": replace(approval, authorization=UUID(int=4)),
        "gate": replace(approval, gate=Gate.VALIDATE, destination_identity="a" * 64),
        "run": replace(approval, run=replace(RUN, run_id=UUID(int=5))),
    }
    with pytest.raises(PermissionError, match="Conflicting"):
        custodian.ledger.claim(alternatives[change])


@pytest.mark.parametrize("change", ["duplicate", "extra", "missing", "rejected", "whitespace"])
def test_manifest_requires_exact_approved_bytes(custodian: OwnerCustodian, change: str) -> None:
    approval = custodian.execution.inventory.current()
    content = approval.manifest()
    variants = {
        "duplicate": content.replace(b"{", b'{"gate":"FREEZE",'),
        "extra": content.replace(b"{", b'{"role":"operator",'),
        "missing": content.replace(b'  "gate": "FREEZE",\n', b""),
        "rejected": content.replace(b"APPROVE", b"DENY"),
        "whitespace": content + b" ",
    }
    with pytest.raises(PermissionError, match="Manifest"):
        custodian.consume(variants[change], SIGNATURE)
    assert custodian.ledger.status(approval) is None


@pytest.mark.parametrize("change", ["expired", "future", "digest", "version", "generation"])
def test_stale_evidence_blocks_claim(custodian: OwnerCustodian, change: str) -> None:
    inventory = custodian.execution.inventory
    assert isinstance(inventory, Mock)
    approval = inventory.current()
    alternatives = {
        "expired": replace(approval, expires=POINT + timedelta(minutes=2)),
        "future": replace(approval, issued=POINT + timedelta(minutes=3)),
        "digest": replace(approval, evidence_hash="0" * 64),
        "version": replace(approval, evidence_version="missing"),
        "generation": replace(approval, worker_generation=5),
    }
    changed = alternatives[change]
    inventory.current.return_value = changed
    with pytest.raises(PermissionError):
        custodian.consume(changed.manifest(), SIGNATURE)
    assert custodian.ledger.status(changed) is None


def test_owner_signature_is_checked_before_the_first_read(custodian: OwnerCustodian) -> None:
    assert isinstance(custodian.verifier, Mock)
    custodian.verifier.verify.side_effect = PermissionError
    with pytest.raises(PermissionError):
        custodian.consume(b"invalid", SIGNATURE)
    inventory = custodian.execution.inventory
    assert isinstance(inventory, Mock)
    inventory.current.assert_not_called()


def test_return_requires_its_own_authorization_and_completed_switch(
    custodian: OwnerCustodian,
) -> None:
    approval = custodian.execution.inventory.current()
    switch = replace(
        approval,
        gate=Gate.SWITCH,
        destination_identity="d" * 64,
        plan_hash="e" * 64,
        package_hash="f" * 64,
        ingress_generation=RUN.generation + 1,
    )
    returning = replace(
        switch,
        gate=Gate.RETURN,
        authorization=UUID(int=4),
        switch_approval=switch.digest(),
        paused_inventory="1" * 64,
        return_generation=5,
    )
    assert custodian.ledger.claim(switch) is None
    with pytest.raises(PermissionError, match="completed switch"):
        custodian.ledger.predecessor(returning)
    custodian.ledger.complete(switch)
    custodian.ledger.predecessor(returning)
    with pytest.raises(PermissionError, match="completed switch"):
        custodian.ledger.predecessor(replace(returning, switch_approval="2" * 64))
    assert custodian.ledger.claim(returning) is None


def test_status_reads_claim_between_strong_reads(custodian: OwnerCustodian) -> None:
    ledger = custodian.ledger
    approval = custodian.execution.inventory.current()
    original = ledger.store.get_strong
    with patch.object(ledger.store, "get_strong") as read:
        read.side_effect = lambda key: (
            ledger.claim(approval) if read.call_count == 1 else original(key)
        )
        assert ledger.status(approval) is ApprovalStatus.STARTED


@pytest.mark.parametrize(
    "condition", ["interrupted", "replaced", "restart", "revision", "missing_table"]
)
def test_validation_requires_matching_freeze_and_destination(
    custodian: OwnerCustodian, condition: str
) -> None:
    execution = custodian.execution
    inventory = execution.inventory
    assert isinstance(inventory, Mock)
    approval = inventory.current()
    if condition == "interrupted":
        with (
            patch.object(ApprovalLedger, "complete", side_effect=TimeoutError),
            pytest.raises(TimeoutError),
        ):
            custodian.consume(approval.manifest(), SIGNATURE)
    if condition != "interrupted":
        custodian.consume(approval.manifest(), SIGNATURE)
    worker = execution.worker
    if condition != "missing_table":
        worker.restore_table(execution.recovery)
    objects = worker.evidence.objects
    reference = objects.put_if_absent(f"{RUN.prefix}approval/VALIDATE.json", EVIDENCE)
    validation = replace(
        approval,
        gate=Gate.VALIDATE,
        authorization=UUID(int=4),
        destination_identity="d" * 64,
        evidence_version=reference.version_id,
        revision="e" * 40 if condition == "revision" else approval.revision,
    )
    inventory.current.return_value = validation
    if condition == "replaced":
        inventory.table_identity.side_effect = lambda table: "c" * 64
    if condition != "restart":
        errors = {
            "interrupted": "Missing completed freeze",
            "revision": "Missing completed freeze",
            "replaced": "Stale recovery context",
            "missing_table": "Incomplete restore prerequisites",
        }
        with pytest.raises(PermissionError, match=errors[condition]):
            custodian.consume(validation.manifest(), SIGNATURE)
        assert custodian.ledger.status(validation) is None
        return
    custodian.consume(validation.manifest(), SIGNATURE)
    restarted = RestoreOrchestrator(RUN, objects, MemoryControlParams(CONTROL), custodian.clock)
    resumed = replace(custodian, execution=replace(execution, worker=restarted))
    with patch.object(TableRestore, "validate", side_effect=AssertionError):
        assert resumed.consume(validation.manifest(), SIGNATURE) == ApprovalStatus.COMPLETED
    assert restarted.replay_store(MemoryStateStore()) is not None


@pytest.mark.parametrize("condition", ["ingress", "drain"])
def test_premature_freeze_does_not_reserve_authorization(
    custodian: OwnerCustodian, condition: str
) -> None:
    inventory = custodian.execution.inventory
    assert isinstance(inventory, Mock)
    approval = inventory.current()
    if condition == "ingress":
        inventory.read_current_email_control.return_value = replace(CONTROL, ingress_generation=4)
    if condition == "drain":
        inventory.freeze_proof.return_value = replace(PROOF, paused_at=custodian.clock.now())
    error = "Unexpected recovery ingress" if condition == "ingress" else "Recovery drain incomplete"
    with pytest.raises(PermissionError, match=error):
        custodian.consume(approval.manifest(), SIGNATURE)
    assert custodian.ledger.status(approval) is None
