from collections import Counter
from dataclasses import dataclass

from invoicing.ports.services.ingress_mode import IngressMode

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

    def _verify_routes(self, expected: "SwitchInventory") -> None:
        if (
            not expected.routes
            or not expected.streams
            or Counter(self.routes) != Counter(expected.routes)
            or Counter(self.streams) != Counter(expected.streams)
            or self.ingress_generation != expected.ingress_generation
            or self.ingress_mode != IngressMode.S3_THEN_TABLE
        ):
            raise ValueError("Unsafe switch routes")

    def verify(self, expected: "SwitchInventory") -> int:
        self._verify_routes(expected)
        if (
            self.previous_writers != 0
            or self.unpublished_events != 0
            or not self.admissions_paused
            or not self.sweep_paused
        ):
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
        self.verify(expected)
        if committed != 0 or writes != 0 or unresolved_effects != 0:
            raise ValueError("Return blocked")
