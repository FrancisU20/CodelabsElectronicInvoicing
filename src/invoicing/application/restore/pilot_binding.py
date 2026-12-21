from collections.abc import Mapping
from dataclasses import dataclass
from re import fullmatch
from typing import Self

from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.state.state_value import StateScalar

MAX_GENERATION = 10**38 - 1
CONTROL = StateKey("RESTORE#CONTROL", "WRITER")
APPLICATION_TABLE = "applicationTable"

PILOT_IDENTITY = "PRODUCTION_PILOT_TABLE_IDENTITY"
PILOT_RUN = "PRODUCTION_PILOT_WRITER_RUN"
PILOT_GENERATION = "PRODUCTION_PILOT_WORKER_GENERATION"
PILOT_WRITER_KEYS = frozenset({PILOT_GENERATION, PILOT_IDENTITY, PILOT_RUN})


@dataclass(frozen=True, slots=True)
class PilotBinding:
    identity: str
    run_id: str
    generation: int

    def __post_init__(self) -> None:
        if (
            not fullmatch("[0-9a-f]{64}", self.identity)
            or not fullmatch("[0-9a-f]{32}", self.run_id)
            or not int(self.run_id, 16)
            or type(self.generation) is not int
            or not 1 <= self.generation <= MAX_GENERATION
        ):
            raise ValueError("Invalid pilot writer binding")

    @classmethod
    def read(cls, settings: Mapping[str, object]) -> Self | None:
        identity = settings.get(PILOT_IDENTITY)
        run = settings.get(PILOT_RUN)
        generation = settings.get(PILOT_GENERATION)
        if (
            not isinstance(identity, str)
            or not isinstance(run, str)
            or not isinstance(generation, str)
            or not fullmatch("[1-9][0-9]*", generation)
        ):
            return None
        try:
            return cls(identity, run, int(generation))
        except ValueError:
            return None

    def fields(self, table: str, *, enabled: bool) -> dict[str, StateScalar]:
        return {
            "tableIdentity": self.identity,
            "runId": self.run_id,
            "workerGeneration": self.generation,
            "enabled": enabled,
            APPLICATION_TABLE: table,
        }

    def require_control(self, store: StateStore, table: str, *, enabled: bool) -> None:
        control = store.get_strong(CONTROL)
        if (
            control is None
            or control.attributes.get("enabled") is not enabled
            or type(control.attributes.get("workerGeneration")) is not int
            or control.attributes != self.fields(table, enabled=enabled)
        ):
            raise ValueError("Unexpected pilot writer control")
