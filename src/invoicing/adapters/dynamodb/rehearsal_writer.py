from dataclasses import dataclass
from re import fullmatch
from uuid import UUID

from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import TRANSACTION_ITEM_LIMIT, StateOperation

CONTROL = StateKey("RESTORE#CONTROL", "WRITER")
MAX_BUSINESS_ACTIONS = TRANSACTION_ITEM_LIMIT - 1


@dataclass(frozen=True, slots=True)
class RehearsalWriter:
    table: str
    identity: str
    run_id: UUID
    generation: int

    def __post_init__(self) -> None:
        if (
            not fullmatch(r"[a-zA-Z0-9_.-]+-restore-" + self.run_id.hex, self.table)
            or self.table.removesuffix("-restore-" + self.run_id.hex).endswith(
                "-restore-" + self.run_id.hex
            )
            or not fullmatch("[a-f0-9]{64}", self.identity)
            or type(self.generation) is not int
            or self.generation < 1
        ):
            raise ValueError("Invalid rehearsal writer")

    def protect(self, operations: tuple[StateOperation, ...]) -> tuple[StateOperation, ...]:
        if not 1 <= len(operations) <= MAX_BUSINESS_ACTIONS or any(
            operation.key == CONTROL for operation in operations
        ):
            raise ValueError("Invalid rehearsal transaction")
        enabled = StateCondition(
            equal={
                "tableIdentity": self.identity,
                "runId": self.run_id.hex,
                "workerGeneration": self.generation,
                "enabled": True,
            }
        )
        return (*operations, StateCheck(CONTROL, (enabled,)))
