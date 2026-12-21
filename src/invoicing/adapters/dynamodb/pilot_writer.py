from dataclasses import dataclass

from invoicing.adapters.dynamodb.rehearsal_writer import (
    is_production_table,
    protect_transaction,
)
from invoicing.application.restore.pilot_binding import PilotBinding
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_store import StateOperation


@dataclass(frozen=True, slots=True)
class PilotWriter:
    table: str
    binding: PilotBinding

    def __post_init__(self) -> None:
        restores = self.table.split("-restore-")[1:]
        if not is_production_table(self.table) or (
            restores
            and (restores[-1] != self.binding.run_id or len(set(restores)) != len(restores))
        ):
            raise ValueError("Invalid pilot writer table")

    def protect(self, operations: tuple[StateOperation, ...]) -> tuple[StateOperation, ...]:
        enabled = StateCondition(equal=self.binding.fields(self.table, enabled=True))
        return protect_transaction(operations, enabled)
