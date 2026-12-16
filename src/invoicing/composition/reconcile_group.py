from dataclasses import dataclass

from invoicing.domain.hashing.canonical_json import JsonValue

FANOUT_SETTING = "RECONCILE_FANOUT"


@dataclass(frozen=True, slots=True)
class ReconcileGroup:
    group: int

    @classmethod
    def from_event(cls, event: JsonValue) -> "ReconcileGroup":
        match event:
            case {"group": int(group), **extra} if not extra and type(group) is int:
                return cls(group)
        raise ValueError("Invalid reconciliation group event")

    def event(self) -> dict[str, JsonValue]:
        return {"group": self.group}
