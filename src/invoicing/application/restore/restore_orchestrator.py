from collections.abc import Callable
from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from re import fullmatch

from invoicing.application.restore.freeze_proof import FreezeProof
from invoicing.application.restore.ingress_cutover import INGRESS_DRAIN, IngressCutover
from invoicing.application.restore.restore_run import RestoreRun
from invoicing.application.restore.restore_step import DEPENDENCIES, MANUAL, RestoreStep
from invoicing.application.restore.table_restore import TableRestore
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.ingress_mode import IngressMode
from invoicing.ports.services.restore_control import RestoreControl

CONTROL_DRAIN = timedelta(seconds=10)


class RestoreOrchestrator:
    def __init__(
        self, run: RestoreRun, objects: ObjectStore, controls: RestoreControl, clock: Clock
    ) -> None:
        self.run = run
        self._objects = objects
        self._controls = controls
        self._clock = clock

    def freeze(self, proof: FreezeProof, approval_digest: str) -> None:
        proof.require_complete()
        self._require_pause()
        now = self._clock.now()
        if proof.paused_at + CONTROL_DRAIN > now or self.run.point > now:
            raise ValueError("Recovery point or cache drain not reached")
        self._execute(RestoreStep.FREEZE, lambda: 0, approval_digest)

    def restore_table(self, recovery: TableRestore) -> int:
        self._bind_table(recovery)
        return self.execute(RestoreStep.TABLE, recovery.restore)

    def validate_table(self, recovery: TableRestore, approval_digest: str) -> int:
        self._bind_table(recovery)
        return self.execute(
            RestoreStep.VALIDATE, recovery.validate, approval_digest=approval_digest
        )

    def _bind_table(self, recovery: TableRestore) -> None:
        if recovery.run != self.run or self._count(RestoreStep.FREEZE) is None:
            raise ValueError("Expected a frozen restore run")
        self._bind("table/target", {"digest": sha256(recovery.destination.encode()).hexdigest()})

    def cutover(self, ingress: IngressCutover) -> int:
        self._bind_table(ingress.recovery)
        step = RestoreStep.CUTOVER
        resumed = self._evidence(step, "started") is not None

        def apply() -> int:
            if self._evidence(step, "sealed") is None:
                ingress.seal(self._controls, resumed=resumed)
                self._record(step, "sealed", self.run.generation)
            ingress.require_sealed(self._controls)
            sealed = self._evidence(step, "sealed")
            if not sealed or sealed[1] != self.run.generation:
                raise ValueError("Missing ingress seal")
            if self._clock.now() < sealed[0] + INGRESS_DRAIN:
                raise ValueError("Ingress drain pending")
            totals = ingress.replay(self._objects)
            if totals.enumerated != totals.applied:
                raise ValueError("Incomplete C1 suppression replay")
            ingress.require_sealed(self._controls)
            self._bind("cutover/c1", {"enumerated": totals.enumerated, "applied": totals.applied})
            return totals.applied

        return self._execute(step, apply, "")

    def execute(
        self, step: RestoreStep, apply: Callable[[], int], *, approval_digest: str = ""
    ) -> int:
        if step == RestoreStep.FREEZE:
            raise ValueError("Use freeze with evidence")
        if step == RestoreStep.CUTOVER:
            raise ValueError("Use cutover with a bound destination")
        return self._execute(step, apply, approval_digest)

    def _execute(self, step: RestoreStep, apply: Callable[[], int], approval: str) -> int:
        if step in MANUAL and not fullmatch("[a-f0-9]{64}", approval):
            raise ValueError("Missing manual approval digest")
        self._bind_run()
        if any(self._count(required) is None for required in DEPENDENCIES[step]):
            raise ValueError("Incomplete restore prerequisites")
        if step in MANUAL:
            self._bind(f"{step}/approval", {"digest": approval})
        completed = self._count(step)
        if completed is not None:
            return completed
        if step not in (RestoreStep.CUTOVER, RestoreStep.CATCH_UP, RestoreStep.SWITCH):
            self._require_pause()
        self._record(step, "started", 0)
        count = apply()
        if type(count) is not int or count < 0:
            raise ValueError("Invalid restore count")
        self._record(step, "completed", count)
        if self._count(step) != count:
            raise ValueError("Conflicting restore counts")
        return count

    def _require_pause(self) -> None:
        control = self._controls.read_email_control()
        if (
            control.mode != EmailControlMode.PAUSED_RESTORE
            or control.ingress_mode != IngressMode.S3_ONLY
            or control.ingress_generation != self.run.generation
        ):
            raise ValueError("Restore pause unavailable")

    def _bind_run(self) -> None:
        self._bind("run", {"point": self.run.point.isoformat(), "generation": self.run.generation})

    def _bind(self, suffix: str, fields: dict[str, JsonValue]) -> None:
        key = f"{self.run.prefix}{suffix}.json"
        content = canonical_json_bytes(fields)
        try:
            self._objects.put_if_absent(key, content)
        except PreconditionFailed:
            previous = self._objects.get(key)
            if not previous or previous.content != content:
                raise ValueError("Conflicting restore evidence") from None

    def _record(self, step: RestoreStep, phase: str, count: int) -> None:
        key = f"{self.run.prefix}{step}/{phase}.json"
        content = canonical_json_bytes({"at": self._clock.now().isoformat(), "count": count})
        try:
            self._objects.put_if_absent(key, content)
        except PreconditionFailed:
            if not self._objects.get(key):
                raise

    def _count(self, step: RestoreStep) -> int | None:
        evidence = self._evidence(step, "completed")
        return evidence[1] if evidence else None

    def _evidence(self, step: RestoreStep, phase: str) -> tuple[datetime, int] | None:
        entry = self._objects.get(f"{self.run.prefix}{step}/{phase}.json")
        if not entry:
            return None
        match loads(entry.content):
            case {"count": int(count), "at": str(stamp)} if type(count) is int and count >= 0:
                return datetime.fromisoformat(stamp), count
        raise ValueError("Invalid restore evidence")
