from dataclasses import dataclass

from contract.activation_kind import ActivationKind
from invoicing.domain.hashing.canonical_json import JsonValue


@dataclass(frozen=True, slots=True)
class Activation:
    sequence: int
    build_run_id: str
    assembly_digest: str
    verified_at: str
    rollback_of: int | None = None

    def fields(self) -> dict[str, JsonValue]:
        rollback = self.rollback_of is not None
        return {
            "activationSequence": self.sequence,
            "activationKind": ActivationKind.ROLLBACK if rollback else ActivationKind.RELEASE,
            **({"rollbackOf": self.rollback_of} if rollback else {}),
            "deployment": {
                "buildRunId": self.build_run_id,
                "assemblyDigest": self.assembly_digest,
                "verifiedAt": self.verified_at,
            },
        }
