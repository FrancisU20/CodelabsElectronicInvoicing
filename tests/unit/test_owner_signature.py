from dataclasses import replace
from pathlib import Path
from subprocess import TimeoutExpired
from unittest.mock import Mock, patch
from uuid import UUID

import pytest

from tests.acceptance.test_restore_orchestrator import RUN
from tests.unit.test_owner_approval import SIGNATURE
from tests.unit.test_owner_approval import custodian as custodian
from tools.recovery.approval_ledger import ApprovalLedger
from tools.recovery.approval_status import ApprovalStatus
from tools.recovery.gate import Gate
from tools.recovery.gate_execution import GateExecution
from tools.recovery.owner_custodian import OwnerCustodian
from tools.recovery.owner_signature import OwnerSignature

pytestmark = pytest.mark.arch("§7.4")


def test_missing_revocations_prevent_signature_verification(tmp_path: Path) -> None:
    signers = tmp_path / "signers"
    signers.touch()
    verifier = OwnerSignature(signers, tmp_path / "missing")
    with patch("tools.recovery.owner_signature.run") as verify, pytest.raises(PermissionError):
        verifier.verify(b"manifest", b"signature")
    verify.assert_not_called()


def test_rejected_signature_uses_fixed_trust_and_deletes_detached_file(tmp_path: Path) -> None:
    signers = tmp_path / "signers"
    revoked = tmp_path / "revoked"
    signers.touch()
    revoked.touch()
    with patch("tools.recovery.owner_signature.run") as verify:
        verify.return_value.returncode = 1
        with pytest.raises(PermissionError):
            OwnerSignature(signers, revoked).verify(b"manifest", b"signature")
    command = verify.call_args.args[0]
    assert command[:-1] == [
        "/usr/bin/ssh-keygen",
        "-Y",
        "verify",
        "-f",
        str(signers),
        "-I",
        "rehearsal-owner",
        "-n",
        "invoicing-rehearsal-dev-v1",
        "-r",
        str(revoked),
        "-s",
    ]
    assert verify.call_args.kwargs["input"] == b"manifest"
    assert not Path(command[-1]).exists()


def test_switch_retry_rechecks_topology_until_return_claim(custodian: OwnerCustodian) -> None:
    approval = custodian.execution.inventory.current()
    switch = replace(
        approval,
        gate=Gate.SWITCH,
        destination_identity="d" * 64,
        plan_hash="e" * 64,
        package_hash="f" * 64,
        ingress_generation=RUN.generation + 1,
    )
    ledger = custodian.ledger
    ledger.claim(switch)
    ledger.complete(switch)
    execution = Mock(spec=GateExecution)
    execution.recovery = custodian.execution.recovery
    execution.inventory.current.return_value = switch
    execution.apply.side_effect = PermissionError("Topology changed")
    resumed = replace(custodian, execution=execution)
    with patch.object(OwnerCustodian, "_require_evidence"):
        with pytest.raises(PermissionError, match="Topology changed"):
            resumed.consume(switch.manifest(), SIGNATURE)
        ledger.claim(
            replace(
                switch,
                gate=Gate.RETURN,
                authorization=UUID(int=4),
                switch_approval=switch.digest(),
                paused_inventory="1" * 64,
                return_generation=5,
            )
        )
        with pytest.raises(PermissionError, match="already advanced"):
            resumed.consume(switch.manifest(), SIGNATURE)
    execution.apply.assert_called_once_with(switch)


@pytest.mark.parametrize("interrupted", [True, False])
def test_return_orders_checks_before_single_effect(
    custodian: OwnerCustodian, interrupted: bool
) -> None:
    execution = custodian.execution
    inventory = execution.inventory
    assert isinstance(inventory, Mock)
    switch = replace(
        inventory.current(),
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
    inventory.current.return_value = returning
    ledger = custodian.ledger
    ledger.claim(switch)
    ledger.complete(switch)
    order = Mock()
    assert isinstance(custodian.verifier, Mock)
    order.attach_mock(custodian.verifier.verify, "signature")
    order.attach_mock(inventory.restore_source, "restore")
    with (
        patch.object(OwnerCustodian, "_require_evidence"),
        patch.object(GateExecution, "_switch_plan"),
        patch.object(GateExecution, "require_ready"),
        patch.object(execution.worker, "verify_return") as verify,
    ):
        order.attach_mock(verify, "check")
        if interrupted:
            with (
                patch.object(ApprovalLedger, "complete", side_effect=TimeoutError),
                pytest.raises(TimeoutError),
            ):
                custodian.consume(returning.manifest(), SIGNATURE)
        if not interrupted:
            custodian.consume(returning.manifest(), SIGNATURE)
        expected = ApprovalStatus.STARTED if interrupted else ApprovalStatus.COMPLETED
        assert custodian.consume(returning.manifest(), SIGNATURE) is expected
    assert [event[0] for event in order.mock_calls] == [
        "signature",
        "signature",
        "check",
        "signature",
        "restore",
        "signature",
    ]


@pytest.mark.parametrize("failure", [PermissionError(), TimeoutExpired("verify", 10)])
def test_verifier_failure_after_claim_prevents_freeze(
    custodian: OwnerCustodian, failure: Exception
) -> None:
    assert isinstance(custodian.verifier, Mock)
    approval = custodian.execution.inventory.current()
    custodian.verifier.verify.side_effect = [None, failure]
    with patch.object(custodian.execution.worker, "freeze") as freeze, pytest.raises(type(failure)):
        custodian.consume(approval.manifest(), SIGNATURE)
    freeze.assert_not_called()
    assert custodian.ledger.status(approval) is ApprovalStatus.STARTED
