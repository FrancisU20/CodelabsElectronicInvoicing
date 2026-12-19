from collections.abc import Mapping
from dataclasses import dataclass

from invoicing.application.signing.signing_custody import SigningCustody
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.state.state_value import StateValue

MODE = "signingCustody"
VERSION = "custodyVersion"


@dataclass(frozen=True, slots=True)
class CustodyPolicy:
    mode: SigningCustody = SigningCustody.CODELABS_MANAGED
    version: int = 1

    def __post_init__(self) -> None:
        if (
            not isinstance(self.mode, SigningCustody)
            or type(self.version) is not int
            or self.version < 1
        ):
            raise ValueError("Invalid signing custody policy")

    @property
    def managed(self) -> bool:
        return self.mode is SigningCustody.CODELABS_MANAGED

    def fields(self) -> dict[str, str | int]:
        return {MODE: self.mode.value, VERSION: self.version}

    @classmethod
    def read(cls, fields: Mapping[str, StateValue | JsonValue]) -> "CustodyPolicy":
        if MODE not in fields and VERSION not in fields:
            return cls()
        mode = fields.get(MODE)
        version = fields.get(VERSION)
        if not isinstance(mode, str) or type(version) is not int:
            raise ValueError("Incomplete signing custody policy")
        return cls(SigningCustody(mode), version)
