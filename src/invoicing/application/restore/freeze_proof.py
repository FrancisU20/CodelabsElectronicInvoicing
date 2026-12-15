from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class FreezeProof:
    paused_at: datetime
    erp_stopped: bool
    series_frozen: bool
    publishers_stopped: bool
    workers_rotated: bool
    drained: bool

    def require_complete(self) -> None:
        checks = (
            self.erp_stopped,
            self.series_frozen,
            self.publishers_stopped,
            self.workers_rotated,
            self.drained,
        )
        if not all(check is True for check in checks):
            raise ValueError("Incomplete freeze evidence")
