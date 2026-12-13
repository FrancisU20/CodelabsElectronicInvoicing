from dataclasses import dataclass

from invoicing.application.due_index import DUE_SHARDS
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.state.due_cursor import DueCursor
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class ReconcileCursor:
    shard: int
    cursor: DueCursor | None = None
    monitor: bool = False

    @classmethod
    def from_event(cls, event: JsonValue) -> "ReconcileCursor":
        match event:
            case {"shard": int(shard), "monitor": bool(monitor), "cursor": raw} if (
                0 <= shard < DUE_SHARDS
            ):
                if raw is None:
                    return cls(shard, monitor=monitor)
                match raw:
                    case {"pk": str(partition), "sk": str(sort), "due": int(due)}:
                        return cls(shard, DueCursor(due, StateKey(partition, sort)), monitor)
        raise ValueError("Invalid reconciliation cursor")

    def event(self) -> dict[str, JsonValue]:
        return {
            "shard": self.shard,
            "monitor": self.monitor,
            "cursor": (
                {
                    "pk": self.cursor.key.partition_key,
                    "sk": self.cursor.key.sort_key,
                    "due": self.cursor.due_at,
                }
                if self.cursor is not None
                else None
            ),
        }
