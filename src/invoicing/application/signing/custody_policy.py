from collections.abc import Mapping
from dataclasses import dataclass

from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.state.state_value import StateValue

MODE = "signingCustody"
VERSION = "custodyVersion"
MANAGED = "CODELABS_MANAGED"


@dataclass(frozen=True, slots=True)
class CustodyPolicy:
    version: int = 1
    archived: bool = False

    def __post_init__(self) -> None:
        if type(self.version) is not int or self.version < 1:
            raise ValueError("Invalid signing custody version")

    def fields(self) -> dict[str, str | int]:
        if self.archived:
            raise ValueError("Historical custody is read only")
        return {MODE: MANAGED, VERSION: self.version}

    @classmethod
    def read(cls, fields: Mapping[str, StateValue | JsonValue]) -> "CustodyPolicy":
        policy = cls.read_evidence(fields)
        if policy.archived or "signingRequestId" in fields:
            raise ValueError("Inactive signing policy")
        return policy

    @classmethod
    def read_evidence(cls, fields: Mapping[str, StateValue | JsonValue]) -> "CustodyPolicy":
        if MODE not in fields and VERSION not in fields:
            return cls()
        mode = fields.get(MODE)
        version = fields.get(VERSION)
        if mode not in (MANAGED, "CLIENT_MANAGED") or type(version) is not int:
            raise ValueError("Invalid signing custody policy")
        return cls(version, archived=mode != MANAGED)
