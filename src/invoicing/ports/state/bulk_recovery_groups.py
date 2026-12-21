from dataclasses import dataclass
from hashlib import sha256
from json import loads
from re import fullmatch
from typing import Self

BULK_RECOVERY_GROUPS = "BULK_RECOVERY_GROUPS"
GROUP_COUNT = 4


@dataclass(frozen=True, slots=True)
class BulkRecoveryGroups:
    slots: tuple[str | None, ...] = ()

    def __post_init__(self) -> None:
        if not self.slots:
            return
        assigned = tuple(slot for slot in self.slots if slot is not None)
        if (
            len(self.slots) != GROUP_COUNT
            or not assigned
            or len(set(assigned)) != len(assigned)
            or not all(fullmatch("[a-f0-9]{64}", digest) for digest in assigned)
        ):
            raise ValueError("Expected distinct issuer digests in fixed recovery slots")

    @classmethod
    def for_pilot(cls, issuer: str) -> Self:
        return cls((sha256(issuer.encode()).hexdigest(), *([None] * (GROUP_COUNT - 1))))

    @classmethod
    def matches_pilot(cls, issuer: str, encoded: object) -> bool:
        if not isinstance(encoded, str):
            return False
        try:
            return cls.read(loads(encoded)) == cls.for_pilot(issuer)
        except ValueError:
            return False

    @classmethod
    def read(cls, value: object) -> Self:
        if not isinstance(value, list) or len(value) != GROUP_COUNT:
            raise ValueError("Invalid bulk recovery groups")
        if not all(entry is None or isinstance(entry, str) for entry in value):
            raise ValueError("Invalid recovery group member")
        return cls(tuple(value))

    def group(self, issuer: str) -> int | None:
        if not self.slots:
            return None
        digest = sha256(issuer.encode()).hexdigest()
        return self.slots.index(digest) if digest in self.slots else None


UNASSIGNED_GROUPS = BulkRecoveryGroups()
