from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from json import dumps
from re import fullmatch
from uuid import UUID

from invoicing.application.restore.restore_run import RestoreRun
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from tools.recovery.gate import Gate
from tools.recovery.owner_signature import NAMESPACE

DIGEST = r"[a-f0-9]{64}"


@dataclass(frozen=True, slots=True)
class Approval:
    gate: Gate
    authorization: UUID
    run: RestoreRun
    revision: str
    source_identity: str
    destination_name_hash: str
    worker_generation: int
    ingress_generation: int
    issued: datetime
    expires: datetime
    evidence_version: str
    evidence_hash: str
    destination_identity: str | None = None
    package_hash: str | None = None
    plan_hash: str | None = None
    switch_approval: str | None = None
    paused_inventory: str | None = None
    return_generation: int | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.gate, Gate)
            or not self.authorization.int
            or not self.run.run_id.int
            or self.run.environment is not FiscalEnvironment.CERTIFICATION
            or not fullmatch("[a-f0-9]{40}", self.revision)
            or not fullmatch(r"[A-Za-z0-9._~+/=-]{1,1024}", self.evidence_version)
            or self.evidence_version == "null"
            or not self.source_identity
            or not self.destination_name_hash
            or not self.evidence_hash
        ):
            raise ValueError("Invalid rehearsal approval")
        self._require_time()
        self._require_gate()

    def _require_time(self) -> None:
        timestamps = (self.issued, self.expires, self.run.point)
        if any(
            stamp.utcoffset() != UTC.utcoffset(None) or stamp.microsecond for stamp in timestamps
        ):
            raise ValueError("Expected whole UTC seconds")
        if not self.run.point <= self.issued < self.expires:
            raise ValueError("Invalid approval window")

    def _require_gate(self) -> None:
        switching = self.gate in (Gate.SWITCH, Gate.RETURN)
        returning = self.gate is Gate.RETURN
        generations = (self.worker_generation, self.ingress_generation, self.run.generation)
        if any(type(value) is not int or value < 1 for value in generations):
            raise ValueError("Invalid generation")
        if self.ingress_generation != self.run.generation + int(switching):
            raise ValueError("Unexpected ingress generation")
        if returning:
            if (
                type(self.return_generation) is not int
                or self.return_generation <= self.worker_generation
            ):
                raise ValueError("Expected a new return generation")
        elif self.return_generation is not None:
            raise ValueError("Unexpected return generation")
        _require_hashes(True, self.source_identity, self.destination_name_hash, self.evidence_hash)
        _require_hashes(self.gate is not Gate.FREEZE, self.destination_identity)
        _require_hashes(switching, self.package_hash, self.plan_hash)
        _require_hashes(returning, self.switch_approval, self.paused_inventory)

    @property
    def evidence(self) -> ObjectRef:
        return ObjectRef(f"{self.run.prefix}approval/{self.gate}.json", self.evidence_version)

    def manifest(self) -> bytes:
        fields = {
            "schema": NAMESPACE,
            "environment": "dev",
            "decision": "APPROVE",
            "gate": self.gate,
            "approvalId": self.authorization.hex,
            "runId": self.run.run_id.hex,
            "revision": self.revision,
            "sourceIdentity": self.source_identity,
            "destinationNameSha256": self.destination_name_hash,
            "cutUtc": self.run.point.isoformat(),
            "workerGeneration": self.worker_generation,
            "ingressGeneration": self.ingress_generation,
            "issuedUtc": self.issued.isoformat(),
            "expiresUtc": self.expires.isoformat(),
            "evidenceVersion": self.evidence_version,
            "evidenceSha256": self.evidence_hash,
            "destinationIdentity": self.destination_identity,
            "packageSha256": self.package_hash,
            "planSha256": self.plan_hash,
            "switchApproval": self.switch_approval,
            "pausedInventory": self.paused_inventory,
            "returnGeneration": self.return_generation,
        }
        document = {key: value for key, value in fields.items() if value is not None}
        return (dumps(document, sort_keys=True, indent=2) + "\n").encode()

    def digest(self) -> str:
        return sha256(self.manifest()).hexdigest()


def _require_hashes(required: bool, *values: str | None) -> None:
    if required and all(value and fullmatch(DIGEST, value) for value in values):
        return
    if not required and all(value is None for value in values):
        return
    raise ValueError("Invalid gate evidence")
