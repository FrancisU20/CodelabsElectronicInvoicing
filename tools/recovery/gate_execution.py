from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from re import fullmatch

from invoicing.application.restore.rehearsal_binding import REHEARSAL_PREFIX, WORKER_GENERATION
from invoicing.application.restore.restore_orchestrator import (
    CONTROL_DRAIN,
    RestoreOrchestrator,
    ReturnReading,
)
from invoicing.application.restore.restore_step import DEPENDENCIES, RestoreStep
from invoicing.application.restore.switch_plan import SwitchPlan
from invoicing.application.restore.table_restore import TableRestore
from invoicing.ports.services.email_control import EmailControl
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.ingress_mode import IngressMode
from tools.recovery.approval import Approval
from tools.recovery.custody_inventory import CustodyInventory
from tools.recovery.gate import Gate


@dataclass(frozen=True, slots=True)
class GateExecution:
    worker: RestoreOrchestrator
    recovery: TableRestore
    inventory: CustodyInventory
    plan: SwitchPlan | None = None

    def require_current(self, approval: Approval) -> None:
        if (
            approval.run != self.worker.run
            or approval.run != self.recovery.run
            or not fullmatch(REHEARSAL_PREFIX + r"restore-[a-f0-9]{32}", self.recovery.source)
            or self.recovery.source.endswith(approval.run.run_id.hex)
            or approval.worker_generation != self.recovery.tables.worker_generation
            or approval.destination_name_hash
            != sha256(self.recovery.destination.encode()).hexdigest()
            or self.inventory.table_identity(self.recovery.source) != approval.source_identity
            or (
                approval.gate is not Gate.FREEZE
                and self.inventory.table_identity(self.recovery.destination)
                != approval.destination_identity
            )
            or self.inventory.current() != approval
        ):
            raise PermissionError("Stale recovery context")
        if approval.gate in (Gate.SWITCH, Gate.RETURN):
            self._switch_plan(approval)
        if approval.gate is Gate.FREEZE:
            self.inventory.freeze_proof().require_complete()

    def require_ready(self, approval: Approval, now: datetime) -> None:
        gate = approval.gate
        dependencies = (
            (RestoreStep.SWITCH,)
            if gate is Gate.RETURN
            else DEPENDENCIES[RestoreStep(gate.lower())]
        )
        if any(not self.worker.evidence.read(f"{step}/completed") for step in dependencies):
            raise PermissionError("Incomplete restore prerequisites")
        generation = approval.ingress_generation
        expected = EmailControl(
            EmailControlMode.PAUSED_RESTORE, False, False, generation, IngressMode.S3_ONLY
        )
        if gate is Gate.SWITCH:
            expected = EmailControl(
                EmailControlMode.OPEN, True, True, generation, IngressMode.S3_THEN_TABLE
            )
        if self.inventory.read_current_email_control() != expected:
            raise PermissionError("Unexpected recovery ingress")
        if gate is Gate.FREEZE and self.inventory.freeze_proof().paused_at + CONTROL_DRAIN > now:
            raise PermissionError("Recovery drain incomplete")

    def _switch_plan(self, approval: Approval) -> SwitchPlan:
        plan = self.plan
        if (
            plan is None
            or plan.package.binding is None
            or plan.package.binding.generation != approval.worker_generation
            or plan.package.identity != approval.destination_identity
            or plan.generation_key != WORKER_GENERATION
            or plan.expected.digest() != approval.plan_hash
            or plan.package.digest != approval.package_hash
            or plan.require_target(approval.ingress_generation) != self.recovery.destination
        ):
            raise PermissionError("Unexpected switch context")
        plan.package.require_source(self.recovery.source, plan.generation_key)
        return plan

    def apply(self, approval: Approval) -> None:
        match approval.gate:
            case Gate.FREEZE:
                self.worker.freeze(self.inventory.freeze_proof(), approval.digest())
            case Gate.VALIDATE:
                self.worker.validate_table(self.recovery, approval.digest())
            case Gate.SWITCH:
                self.worker.switch(
                    self.recovery,
                    self._switch_plan(approval),
                    self.inventory.switch_reading,
                    approval_digest=approval.digest(),
                )
            case Gate.RETURN:
                self._return(approval)

    def _return(self, approval: Approval) -> None:
        def observe() -> ReturnReading:
            reading = self.inventory.return_reading()
            if reading[0].digest() != approval.paused_inventory:
                raise PermissionError("Unexpected paused inventory")
            return reading

        if not approval.switch_approval:
            raise PermissionError("Missing switch reference")
        self.worker.verify_return(
            self.recovery,
            self._switch_plan(approval),
            observe,
            approval_digest=approval.switch_approval,
        )
