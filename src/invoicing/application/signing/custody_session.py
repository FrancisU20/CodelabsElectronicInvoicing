from dataclasses import dataclass
from hashlib import sha256

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.signing.custody_policy import MANAGED
from invoicing.application.signing.custody_records import (
    FINGERPRINT,
    audit,
    number,
    profile_for,
    text_field,
)
from invoicing.ports.services.clock import Clock
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore


@dataclass(frozen=True, slots=True)
class CustodySession:
    store: StateStore
    clock: Clock
    target: AdmissionTarget
    actor: str

    @property
    def now(self) -> int:
        return int(self.clock.now().timestamp())

    def profile(self) -> StateItem:
        return profile_for(self.store, self.target)

    def approval(self, name: str, profile: StateItem) -> StateCheck:
        key = StateKey(f"APPROVAL#{self.target.environment}#{self.target.issuer_id}", name)
        record = self.store.get_strong(key)
        if record is None or number(record, "validUntil") <= self.now:
            raise ValueError("Issuer approval missing")
        return StateCheck(
            key,
            (
                StateCondition(
                    equal={
                        "ruc": text_field(profile, "ruc"),
                        "mode": MANAGED,
                        "validUntil": number(record, "validUntil"),
                        "approved": True,
                    }
                ),
            ),
        )

    def event(self, operation: str, version: str, fingerprint: str) -> StatePut:
        write = audit(self.target, sha256(self.actor.encode()).hexdigest(), operation, version)
        write.state_item.attributes.update(
            {"at": self.now, FINGERPRINT: fingerprint, "outcome": "ACCEPTED"}
        )
        return write
