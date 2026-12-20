from __future__ import annotations

from dataclasses import dataclass

from invoicing.application.dispatch.slot_lease import SlotLease
from invoicing.domain.dispatch.attempt_phase import AttemptPhase
from invoicing.ports.state.state_item import StateItem


@dataclass(frozen=True, slots=True)
class AttemptState:
    phase: AttemptPhase
    not_before: int
    lease: SlotLease | None = None

    @classmethod
    def read(cls, record: StateItem) -> AttemptState:
        match record.attributes:
            case {"phase": AttemptPhase.WAITING_SLOT, "notBefore": int(allowed)} if (
                type(allowed) is int
            ):
                return cls(AttemptPhase.WAITING_SLOT, allowed)
            case {
                "phase": AttemptPhase.SENDING,
                "notBefore": int(allowed),
                "environmentSlot": int(environment),
                "issuerSlot": int(issuer),
                "sendLeaseUntil": int(until),
            } if all(type(value) is int for value in (allowed, environment, issuer, until)):
                version = record.attributes.get("circuitVersion", 0)
                if type(version) is not int:
                    raise ValueError("Invalid SOAP circuit version")
                probe = record.attributes.get("circuitProbe") is True
                return cls(
                    AttemptPhase.SENDING,
                    allowed,
                    SlotLease(environment, issuer, until, version, probe),
                )
            case _:
                raise ValueError("Invalid dispatch attempt state")
