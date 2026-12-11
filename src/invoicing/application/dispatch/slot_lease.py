from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SlotLease:
    environment_slot: int
    issuer_slot: int
    until: int
