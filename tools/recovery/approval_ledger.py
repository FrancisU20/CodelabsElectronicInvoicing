from dataclasses import dataclass
from hashlib import sha256
from json import dumps

from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict
from tools.recovery.approval import Approval
from tools.recovery.approval_status import ApprovalStatus
from tools.recovery.gate import Gate

ABSENT = (StateCondition(item_exists=False),)


def _operation(approval: Approval, gate: Gate) -> StateKey:
    return StateKey(f"REHEARSAL#{approval.run.run_id.hex}", gate.value)


def _identifier(approval: Approval) -> StateKey:
    return StateKey(f"AUTHORIZATION#{approval.authorization.hex}", "CLAIM")


def _context(approval: Approval, gate: Gate) -> str:
    fields = (
        approval.run.run_id.hex,
        approval.run.point.isoformat(),
        approval.run.generation,
        approval.worker_generation,
        approval.revision,
        approval.source_identity,
        approval.destination_name_hash,
        None if gate is Gate.FREEZE else approval.destination_identity,
    )
    return sha256(dumps(fields).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class ApprovalLedger:
    store: StateStore

    def claim(self, approval: Approval) -> ApprovalStatus | None:
        digest = approval.digest()
        operation = _operation(approval, approval.gate)
        claim = StateItem(_identifier(approval), {"digest": digest})
        started = StateItem(
            operation,
            {
                "digest": digest,
                "status": ApprovalStatus.STARTED,
                "context": _context(approval, approval.gate),
            },
        )
        try:
            self.store.transact((StatePut(claim, ABSENT), StatePut(started, ABSENT)))
        except (PreconditionFailed, WriteConflict):
            status = self.status(approval)
            if status is None:
                raise
            return status
        return None

    def status(self, approval: Approval) -> ApprovalStatus | None:
        identifier = self.store.get_strong(_identifier(approval))
        operation = self.store.get_strong(_operation(approval, approval.gate))
        if identifier is None and operation is None:
            return None
        if identifier is None:
            identifier = self.store.get_strong(_identifier(approval))
        digest = approval.digest()
        if (
            identifier is None
            or operation is None
            or identifier.attributes.get("digest") != digest
            or operation.attributes.get("digest") != digest
            or operation.attributes.get("context") != _context(approval, approval.gate)
        ):
            raise PermissionError("Conflicting authorization or operation")
        return ApprovalStatus(str(operation.attributes["status"]))

    def complete(self, approval: Approval) -> None:
        expected = StateCondition(
            equal={"digest": approval.digest(), "status": ApprovalStatus.STARTED}
        )
        update = StateChanges(assign={"status": ApprovalStatus.COMPLETED})
        self.store.transact((StatePatch(_operation(approval, approval.gate), update, (expected,)),))

    def predecessor(self, approval: Approval) -> tuple[Gate, str] | None:
        if approval.gate is Gate.FREEZE:
            return None
        gate = {Gate.VALIDATE: Gate.FREEZE, Gate.SWITCH: Gate.VALIDATE, Gate.RETURN: Gate.SWITCH}[
            approval.gate
        ]
        previous = self.store.get_strong(_operation(approval, gate))
        if (
            not previous
            or previous.attributes.get("status") != ApprovalStatus.COMPLETED
            or previous.attributes.get("context") != _context(approval, gate)
        ):
            raise PermissionError(f"Missing completed {gate.lower()}")
        digest = previous.attributes.get("digest")
        if not isinstance(digest, str) or (
            gate is Gate.SWITCH and digest != approval.switch_approval
        ):
            raise PermissionError(f"Conflicting completed {gate.lower()}")
        return gate, digest

    def require_latest(self, approval: Approval) -> None:
        successor = {Gate.VALIDATE: Gate.SWITCH, Gate.SWITCH: Gate.RETURN}[approval.gate]
        if self.store.get_strong(_operation(approval, successor)) is not None:
            raise PermissionError("Recovery already advanced")
