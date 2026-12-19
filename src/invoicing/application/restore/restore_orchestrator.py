from collections.abc import Callable
from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from re import fullmatch
from uuid import uuid4

from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.restore.freeze_proof import FreezeProof
from invoicing.application.restore.ingress_cutover import INGRESS_DRAIN, IngressCutover
from invoicing.application.restore.mail_reopening import MailReopening
from invoicing.application.restore.restore_evidence import RestoreEvidence
from invoicing.application.restore.restore_run import RestoreRun
from invoicing.application.restore.restore_step import DEPENDENCIES, MANUAL, RestoreStep
from invoicing.application.restore.switch_inventory import SwitchInventory
from invoicing.application.restore.table_restore import TableRestore
from invoicing.domain.hashing.canonical_json import canonical_json_bytes
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.email_control import EmailControl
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
        self.evidence = RestoreEvidence(run, objects)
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
        recovery.tables.require_context(
            self._objects, self.run.prefix, self.run.generation, self.run.point
        )
        self.evidence.bind(
            "table/target", {"digest": sha256(recovery.destination.encode()).hexdigest()}
        )

        if self._count(RestoreStep.TABLE) is not None:
            recovery.tables.verify_origin(recovery.source, recovery.destination, self.run.point)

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
            self.evidence.bind(
                "cutover/c1", {"enumerated": totals.enumerated, "applied": totals.applied}
            )
            return totals.applied

        return self._execute(step, apply, "")

    def reopen(self, mail: MailReopening) -> int:
        self._bind_table(mail.cut.recovery)
        step = RestoreStep.CATCH_UP

        def apply() -> int:
            current = mail.require_control(self._controls)
            self._check_enabled(current)
            total = mail.clean_pass(self._objects)
            if not self._objects.get(f"{self.run.prefix}{step}/c2.json"):
                self.evidence.bind(f"{step}/c2", {"enumerated": total, "applied": total})
            ready = mail.ready(self._objects, self._controls, self._clock)
            tuple(map(lambda provider: self._record(step, provider, ready[provider]), ready))
            if current != mail.require_control(self._controls):
                raise ValueError("Provider control changed during catch-up")
            target = EmailControl(
                EmailControlMode.OPEN,
                current.ses_enabled or EmailProvider.SES in ready,
                current.brevo_enabled or EmailProvider.BREVO in ready,
                current.ingress_generation,
                current.ingress_mode,
            )
            if current != target and (target.ses_enabled or target.brevo_enabled):
                self._controls.transition_email_control(current, target)
            if not (target.ses_enabled and target.brevo_enabled):
                raise ValueError("Provider reconciliation pending")
            return total

        return self._execute(step, apply, "")

    def _check_enabled(self, current: EmailControl) -> None:
        step = RestoreStep.CATCH_UP
        if (
            current.ses_enabled
            and not self._evidence(step, EmailProvider.SES)
            or current.brevo_enabled
            and not self._evidence(step, EmailProvider.BREVO)
        ):
            raise ValueError("Provider opened without recovery evidence")

    def switch(
        self,
        recovery: TableRestore,
        expected: SwitchInventory,
        observe: Callable[[], SwitchInventory],
        *,
        approval_digest: str,
    ) -> int:
        table = expected.require_target(self.run.generation + 1)
        if table != recovery.destination or recovery.run != self.run:
            raise ValueError("Wrong switch destination")
        plan = expected.digest()

        def verify() -> int:
            if self._count(RestoreStep.TABLE) is None:
                raise ValueError("Missing table restore")
            self._bind_table(recovery)
            if self._count(RestoreStep.SWITCH) is not None and not self.evidence.read(
                "switch/verified"
            ):
                raise ValueError("Missing switch verification")
            count = self._observe_switch(expected, observe)
            self.evidence.bind("switch/verified", {"digest": plan, "count": count})
            return count

        return self._execute(RestoreStep.SWITCH, verify, approval_digest, plan=plan)

    def _observe_switch(
        self, expected: SwitchInventory, observe: Callable[[], SwitchInventory]
    ) -> int:
        observed = observe()
        control = self._controls.read_current_email_control()
        verified = False
        try:
            if (
                control.ingress_generation != expected.ingress_generation
                or control.ingress_mode != IngressMode.S3_THEN_TABLE
                or control.mode != EmailControlMode.OPEN
                or not control.ses_enabled
                or not control.brevo_enabled
            ):
                raise ValueError("Unsafe switch ingress")
            count = observed.verify(expected)
            verified = True
            return count
        finally:
            self.evidence.bind(
                f"switch/observations/{uuid4().hex}",
                {
                    "at": self._clock.now().isoformat(),
                    "digest": observed.digest(),
                    "verified": verified,
                },
            )

    def execute(
        self, step: RestoreStep, apply: Callable[[], int], *, approval_digest: str = ""
    ) -> int:
        if step == RestoreStep.SWITCH:
            raise ValueError("Use switch with a live inventory")
        if step == RestoreStep.FREEZE:
            raise ValueError("Use freeze with evidence")
        if step == RestoreStep.CUTOVER:
            raise ValueError("Use cutover with a bound destination")
        if step == RestoreStep.CATCH_UP:
            raise ValueError("Use reopen after C1 prerequisites")
        return self._execute(step, apply, approval_digest)

    def _execute(
        self, step: RestoreStep, apply: Callable[[], int], approval: str, *, plan: str = ""
    ) -> int:
        if step in MANUAL and not fullmatch("[a-f0-9]{64}", approval):
            raise ValueError("Missing manual approval digest")
        self._bind_run()
        if any(self._count(required) is None for required in DEPENDENCIES[step]):
            raise ValueError("Incomplete restore prerequisites")
        if step == RestoreStep.SWITCH:
            self.evidence.bind("switch/approval", {"digest": approval, "plan": plan})
        elif step in MANUAL:
            self.evidence.bind(f"{step}/approval", {"digest": approval})
        completed = self._count(step)
        if completed is not None:
            if step == RestoreStep.SWITCH and apply() != completed:
                raise ValueError("Conflicting restore counts")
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
        self.evidence.bind(
            "run", {"point": self.run.point.isoformat(), "generation": self.run.generation}
        )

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
