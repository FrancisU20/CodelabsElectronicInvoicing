from dataclasses import dataclass
from re import fullmatch
from uuid import UUID

from invoicing.application.restore.pilot_binding import APPLICATION_TABLE
from invoicing.application.restore.pilot_binding import CONTROL as CONTROL
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_store import TRANSACTION_ITEM_LIMIT, StateOperation

MAX_BUSINESS_ACTIONS = TRANSACTION_ITEM_LIMIT - 1


RESTORE_SUFFIX = r"(?:-restore-[a-f0-9]{32})*"


def is_production_table(name: str) -> bool:
    return fullmatch("invoicing-production" + RESTORE_SUFFIX, name) is not None


def protect_transaction(
    operations: tuple[StateOperation, ...], condition: StateCondition
) -> tuple[StateOperation, ...]:
    if not 1 <= len(operations) <= MAX_BUSINESS_ACTIONS or any(
        operation.key == CONTROL for operation in operations
    ):
        raise ValueError("Invalid protected transaction")
    return (*operations, StateCheck(CONTROL, (condition,)))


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
        enabled = StateCondition(
            equal={
                "tableIdentity": self.identity,
                "runId": self.run_id.hex,
                "workerGeneration": self.generation,
                "enabled": True,
            },
            absent=frozenset({APPLICATION_TABLE})
            if is_production_table(self.table)
            else frozenset(),
        )
        return protect_transaction(operations, enabled)
