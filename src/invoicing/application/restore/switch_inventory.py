from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from json import dumps

from invoicing.ports.services.ingress_mode import IngressMode

SWEEPER = "admission-sweeper"
WorkerRoute = tuple[str, str, int]


@dataclass(frozen=True)
class SwitchInventory:
    routes: tuple[WorkerRoute, ...]
    streams: tuple[tuple[str, WorkerRoute], ...]
    ingress_generation: int
    ingress_mode: IngressMode
    previous_writers: int | None
    unpublished_events: int | None
    admissions_paused: bool
    sweep_paused: bool

    def digest(self) -> str:
        ordered = replace(
            self, routes=tuple(sorted(self.routes)), streams=tuple(sorted(self.streams))
        )
        return sha256(dumps(asdict(ordered), sort_keys=True).encode()).hexdigest()

    def require_target(self, generation: int) -> str:
        if (
            type(self.ingress_generation) is not int
            or generation < 1
            or self.ingress_generation != generation
        ):
            raise ValueError("Invalid switch ingress generation")
        if not self.routes or not self.streams:
            raise ValueError("Incomplete switch plan")
        table = self._target_table()
        if len(set(self.streams)) != len(self.streams) or any(
            not stream or worker not in self.routes for stream, worker in self.streams
        ):
            raise ValueError("Invalid switch consumers")
        self._require_frozen()
        return table

    def _target_table(self) -> str:
        names = {name for name, _, _ in self.routes}
        tables = {table for _, table, _ in self.routes}
        epochs = {epoch for _, _, epoch in self.routes}
        if not all(type(epoch) is int for _, _, epoch in self.routes):
            raise ValueError("Invalid worker generation")
        if len(names) != len(self.routes) or not all(names) or len(tables) != 1 or len(epochs) != 1:
            raise ValueError("Ambiguous switch plan")
        if SWEEPER not in names:
            raise ValueError("Missing switch sweeper")
        (table,) = tables
        (epoch,) = epochs
        if not table or epoch < 1:
            raise ValueError("Invalid switch generation")
        return table

    def _require_frozen(self) -> None:
        if (
            self.ingress_mode != IngressMode.S3_THEN_TABLE
            or not _zero(self.previous_writers)
            or not _zero(self.unpublished_events)
            or self.admissions_paused is not True
            or self.sweep_paused is not True
        ):
            raise ValueError("Unsafe switch inventory")

    def verify(self, expected: "SwitchInventory") -> int:
        expected.require_target(expected.ingress_generation)
        if self.digest() != expected.digest():
            raise ValueError("Unsafe switch inventory")
        return len(self.routes)

    def allow_return(
        self,
        expected: "SwitchInventory",
        *,
        committed: int | None,
        writes: int | None,
        unresolved_effects: int | None,
    ) -> None:
        expected.require_target(expected.ingress_generation)
        comparison = replace(expected, ingress_mode=IngressMode.S3_ONLY)
        if self.digest() != comparison.digest():
            raise ValueError("Unsafe return inventory")
        if not all(map(_zero, (committed, writes, unresolved_effects))):
            raise ValueError("Return blocked")


def _zero(count: int | None) -> bool:
    return type(count) is int and count == 0
