from dataclasses import dataclass
from hashlib import sha256

from invoicing.domain.hashing.canonical_json import canonical_json_bytes
from invoicing.ports.services.clock import Clock
from tools.recovery.approval import Approval
from tools.recovery.approval_ledger import ApprovalLedger
from tools.recovery.approval_status import ApprovalStatus
from tools.recovery.gate import Gate
from tools.recovery.gate_execution import GateExecution
from tools.recovery.owner_signature import OwnerSignature


@dataclass(frozen=True, slots=True)
class OwnerCustodian:
    verifier: OwnerSignature
    ledger: ApprovalLedger
    execution: GateExecution
    clock: Clock

    def consume(self, manifest: bytes, signature: bytes) -> ApprovalStatus:
        self.verifier.verify(manifest, signature)
        approval = self.execution.inventory.current()
        if manifest != approval.manifest():
            raise PermissionError("Manifest differs from the custodian challenge")
        with self.execution.recovery.validation():
            return self._consume(approval, signature)

    def _consume(self, approval: Approval, signature: bytes) -> ApprovalStatus:
        existing = self.ledger.status(approval)
        if existing is not None:
            return self._resume(approval, existing)
        self._require_evidence(approval)
        self.execution.require_current(approval)
        self._require_validity(approval)
        self.execution.require_ready(approval, self.clock.now())
        existing = self.ledger.claim(approval)
        if existing is not None:
            return self._resume(approval, existing)
        self.execution.require_current(approval)
        self.verifier.verify(approval.manifest(), signature)
        self._require_validity(approval)
        self.execution.apply(approval)
        if approval.gate is Gate.RETURN:
            self.execution.require_current(approval)
            self.verifier.verify(approval.manifest(), signature)
            self._require_validity(approval)
            self.execution.inventory.restore_source(approval)
        self.ledger.complete(approval)
        return ApprovalStatus.COMPLETED

    def _resume(self, approval: Approval, status: ApprovalStatus) -> ApprovalStatus:
        if status is ApprovalStatus.STARTED:
            return status
        self._require_evidence(approval)
        self.execution.require_current(approval)
        self._require_validity(approval)
        if approval.gate in (Gate.VALIDATE, Gate.SWITCH):
            self.ledger.require_latest(approval)
            self._revalidate(approval)
        return status

    def _revalidate(self, approval: Approval) -> None:
        journal = self.execution.worker.evidence
        if approval.gate is Gate.SWITCH:
            if journal.read("switch/completed") is None or journal.read("switch/approval") is None:
                raise PermissionError("Invalid switch receipt")
            self.execution.apply(approval)
            return
        if approval.gate is Gate.VALIDATE:
            if (
                journal.read("validate/completed") is None
                or journal.read("switch/started") is not None
                or journal.read("validate/approval")
                != canonical_json_bytes({"digest": approval.digest()})
            ):
                raise PermissionError("Invalid validation receipt")
            self.execution.apply(approval)

    def _require_evidence(self, approval: Approval) -> None:
        previous = self.ledger.predecessor(approval)
        if previous and previous[0] is not Gate.SWITCH:
            gate, digest = previous
            journal = self.execution.worker.evidence
            if (
                journal.read(f"{gate.lower()}/approval") != canonical_json_bytes({"digest": digest})
                or journal.read(f"{gate.lower()}/completed") is None
            ):
                raise PermissionError("Missing previous approval evidence")
        expected = approval.evidence
        objects = self.execution.worker.evidence.objects
        snapshot = objects.get(expected.key, version_id=expected.version_id)
        if (
            snapshot is None
            or snapshot.reference != expected
            or not snapshot.content
            or sha256(snapshot.content).hexdigest() != approval.evidence_hash
        ):
            raise PermissionError("Missing or changed approval evidence")

    def _require_validity(self, approval: Approval) -> None:
        if not approval.issued <= self.clock.now() < approval.expires:
            raise PermissionError("Approval outside validity window")
