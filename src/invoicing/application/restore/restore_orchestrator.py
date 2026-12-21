from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from re import fullmatch
from uuid import uuid4

from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.restore.freeze_proof import FreezeProof
from invoicing.application.restore.ingress_cutover import INGRESS_DRAIN, IngressCutover
from invoicing.application.restore.mail_reopening import MailReopening
from invoicing.application.restore.pilot_binding import CONTROL, PilotBinding
from invoicing.application.restore.restore_evidence import RestoreEvidence
from invoicing.application.restore.restore_run import RestoreRun
from invoicing.application.restore.restore_step import DEPENDENCIES, MANUAL, RestoreStep
from invoicing.application.restore.series_inventory import TABLE_TARGET, unbound_replay
from invoicing.application.restore.switch_inventory import SwitchInventory
from invoicing.application.restore.switch_plan import SwitchPlan
from invoicing.application.restore.table_restore import TableRestore
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.email_control import EmailControl
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.ingress_mode import IngressMode
from invoicing.ports.services.restore_control import RestoreControl
from invoicing.ports.state.bulk_recovery_groups import BulkRecoveryGroups
from invoicing.ports.state.state_store import StateStore

ReturnReading = tuple[SwitchInventory, int | None, int | None, int | None]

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
        self._validated_table: TableRestore | None = None

    def freeze(self, proof: FreezeProof, approval_digest: str) -> None:
        proof.require_complete()
        self._require_pause()
        now = self._clock.now()
        if proof.paused_at + CONTROL_DRAIN > now or self.run.point > now:
            raise ValueError("Recovery point or cache drain not reached")
        self._execute(RestoreStep.FREEZE, lambda: 0, approval_digest)

    @contextmanager
    def _validation(self, recovery: TableRestore) -> Iterator[None]:
        previous = self._validated_table
        if previous is not None and previous.tables is not recovery.tables:
            previous.tables.revoke()
        self._validated_table = None
        with recovery.validation():
            yield

    def restore_table(self, recovery: TableRestore) -> int:
        self._bind_table(recovery, initial=True)
        return self._execute(RestoreStep.TABLE, recovery.restore, "")

    def validate_table(self, recovery: TableRestore, approval_digest: str) -> int:
        with self._validation(recovery):
            self._bind_table(recovery, initial=True)

            def validate() -> int:
                count = recovery.validate()
                recovery.check_series(self.evidence, None, initial=True)
                return count

            count = self.execute(RestoreStep.VALIDATE, validate, approval_digest=approval_digest)
            self._validated_table = recovery
            return count

    def _bind_target(self, target: dict[str, JsonValue]) -> None:
        if (
            self._evidence(RestoreStep.TABLE, "started")
            or self._count(RestoreStep.TABLE) is not None
        ):
            if self.evidence.read(TABLE_TARGET) != canonical_json_bytes(target):
                raise ValueError("Conflicting recovery target")
            return
        self.evidence.bind(TABLE_TARGET, target)

    def _bind_table(self, recovery: TableRestore, *, initial: bool = False) -> None:
        with self._validation(recovery):
            if recovery.run != self.run or self._count(RestoreStep.FREEZE) is None:
                raise ValueError("Expected a frozen restore run")
            recovery.tables.require_context(
                self._objects, self.run.prefix, self.run.generation, self.run.point
            )
            self._bind_target({"digest": sha256(recovery.destination.encode()).hexdigest()})

            if self._count(RestoreStep.TABLE) is not None:
                recovery.tables.verify_origin(recovery.source, recovery.destination, self.run.point)
            validated = self._count(RestoreStep.VALIDATE)
            if validated is None and not initial:
                raise ValueError("Missing validation prerequisites")
            if validated is not None:
                recovery.recheck(validated)
                recovery.check_series(self.evidence, self._count(RestoreStep.SERIES))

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
            total = mail.clean_pass(self._objects, self._controls, self._clock)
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
        plan: SwitchPlan,
        observe: Callable[[], SwitchInventory],
        *,
        approval_digest: str,
    ) -> int:
        with self._validation(recovery):
            table = plan.expected.require_target(self.run.generation + 1)
            if table != recovery.destination or recovery.run != self.run:
                raise ValueError("Wrong switch destination")
            stream = plan.package.require_routes(plan.expected)
            self._require_worker_generation(recovery, plan)
            if self.evidence.read("switch/approval") is None:
                self._bind_table(recovery)
                recovery.tables.require_stream(table, stream, identity=plan.package.identity)
            digest = plan.expected.digest()

            def verify() -> int:
                count = self._observe_switch(recovery, plan, observe)
                self.evidence.bind("switch/verified", {"digest": digest, "count": count})
                return count

            return self._execute(RestoreStep.SWITCH, verify, approval_digest, plan=plan)

    def verify_return(
        self,
        recovery: TableRestore,
        plan: SwitchPlan,
        observe: Callable[[], ReturnReading],
        *,
        approval_digest: str,
    ) -> None:
        with self._validation(recovery):
            if self._count(RestoreStep.SWITCH) is None:
                raise ValueError("Missing completed switch")
            if self.evidence.read("switch/approval") != canonical_json_bytes(
                plan.fields(approval_digest)
            ):
                raise ValueError("Conflicting return plan")
            if plan.require_target(self.run.generation + 1) != recovery.destination:
                raise ValueError("Wrong return destination")
            self._require_worker_generation(recovery, plan)
            self._bind_run()
            self._observe_switch(recovery, plan, observe, returning=True)

    def _observe_switch(
        self,
        recovery: TableRestore,
        plan: SwitchPlan,
        observe: Callable[[], SwitchInventory | ReturnReading],
        *,
        returning: bool = False,
    ) -> int:
        attempt: dict[str, JsonValue] = {
            "at": self._clock.now().isoformat(),
            "returning": returning,
            "verified": False,
        }
        try:
            self._verify_destination(recovery, plan)
            pilot = plan.package.pilot
            self._require_pilot_controls(recovery, pilot, returning)
            reading = observe()
            self._require_pilot_controls(recovery, pilot, returning)
            if returning != isinstance(reading, tuple):
                raise ValueError("Invalid switch reading")
            observed = reading[0] if isinstance(reading, tuple) else reading
            attempt["digest"] = observed.digest()
            if isinstance(reading, tuple):
                self._verify_return_reading(plan.expected, reading, attempt)
            else:
                self._verify_ingress(plan.expected)
                reading.verify(plan.expected)
            attempt["verified"] = True
            return len(observed.routes)
        finally:
            self.evidence.bind(f"switch/observations/{uuid4().hex}", attempt)

    def _verify_return_reading(
        self, expected: SwitchInventory, reading: ReturnReading, attempt: dict[str, JsonValue]
    ) -> None:
        observed, committed, writes, effects = reading
        attempt.update(committed=committed, writes=writes, unresolvedEffects=effects)
        control = self._controls.read_current_email_control()
        if (
            control.mode != EmailControlMode.PAUSED_RESTORE
            or control.ingress_generation != expected.ingress_generation
            or control.ingress_mode != IngressMode.S3_ONLY
            or observed.ingress_mode != control.ingress_mode
            or control.ses_enabled
            or control.brevo_enabled
        ):
            raise ValueError("Expected paused return ingress")
        observed.allow_return(
            expected, committed=committed, writes=writes, unresolved_effects=effects
        )

    @staticmethod
    def _require_worker_generation(recovery: TableRestore, plan: SwitchPlan) -> None:
        plan.package.require_source(recovery.source, plan.generation_key)
        if plan.package.pilot and plan.package.pilot.run_id != recovery.run.run_id.hex:
            raise ValueError("Unexpected pilot writer run")
        generation = recovery.tables.worker_generation
        if type(generation) is not int or any(
            epoch != generation for _, _, epoch in plan.expected.routes
        ):
            raise ValueError("Unexpected recovery worker generation")

    @staticmethod
    def _require_pilot_controls(
        recovery: TableRestore, pilot: PilotBinding | None, returning: bool
    ) -> None:
        if pilot is None:
            return
        source = recovery.tables.state(recovery.source).get_strong(CONTROL)
        if source is None or source.attributes.get("enabled") is not False:
            raise ValueError("Unsealed pilot source writer")
        pilot.require_control(
            recovery.tables.state(recovery.destination), recovery.destination, enabled=not returning
        )

    def _verify_destination(self, recovery: TableRestore, plan: SwitchPlan) -> None:
        if self._count(RestoreStep.TABLE) is None:
            raise ValueError("Missing table restore")
        self._bind_table(recovery)
        issuer = plan.package.pilot_issuer
        if issuer and recovery.tables.state(
            recovery.destination
        ).bulk_groups != BulkRecoveryGroups.for_pilot(issuer):
            raise ValueError("Unexpected pilot recovery group")
        stream = plan.package.require_routes(plan.expected)
        recovery.tables.require_stream(recovery.destination, stream, identity=plan.package.identity)
        plan.verify_topology(plan.package, recovery.source, plan.expected, plan.generation_key)
        completed = self._count(RestoreStep.SWITCH)
        if completed is not None and self.evidence.read("switch/verified") != canonical_json_bytes(
            {"digest": plan.expected.digest(), "count": completed}
        ):
            raise ValueError("Missing switch verification")

    def _verify_ingress(self, expected: SwitchInventory) -> None:
        control = self._controls.read_current_email_control()
        if (
            control.ingress_generation != expected.ingress_generation
            or control.ingress_mode != IngressMode.S3_THEN_TABLE
            or control.mode != EmailControlMode.OPEN
            or not control.ses_enabled
            or not control.brevo_enabled
        ):
            raise ValueError("Unsafe switch ingress")

    def execute(
        self, step: RestoreStep, apply: Callable[[], int], *, approval_digest: str = ""
    ) -> int:
        if step == RestoreStep.TABLE:
            self._bind_target({"unbound": True})
        if step == RestoreStep.SWITCH:
            raise ValueError("Use switch with a live inventory")
        if step == RestoreStep.FREEZE:
            raise ValueError("Use freeze with evidence")
        if step == RestoreStep.CUTOVER:
            raise ValueError("Use cutover with a bound destination")
        if step == RestoreStep.CATCH_UP:
            raise ValueError("Use reopen after C1 prerequisites")
        if step in (
            RestoreStep.ADMISSIONS,
            RestoreStep.OWNERS,
            RestoreStep.REFERENCES,
            RestoreStep.SERIES,
            RestoreStep.DELIVERIES,
        ):
            self._require_validated_table()
        return self._execute(step, apply, approval_digest)

    def replay_store(self, unbound: StateStore) -> StateStore:
        recovery = self._replay_target()
        if recovery is None:
            if unbound_replay(self.evidence):
                return unbound
            raise ValueError("Repeat table validation before replay")
        return recovery.tables.state(recovery.destination)

    def _replay_target(self) -> TableRestore | None:
        recovery = self._validated_table
        if recovery is None:
            return None
        with self._validation(recovery):
            if self._count(RestoreStep.VALIDATE) is None or unbound_replay(self.evidence):
                raise ValueError("Missing validated recovery target")
            self._validated_table = recovery
            return recovery

    def _require_validated_table(self) -> None:
        recovery = self._replay_target()
        if recovery is None:
            if self._count(RestoreStep.VALIDATE) is None:
                raise ValueError("Missing validation prerequisites")
            if unbound_replay(self.evidence):
                return
            raise ValueError("Repeat table validation before replay")
        self._bind_table(recovery)
        self._validated_table = recovery

    def _execute(
        self,
        step: RestoreStep,
        apply: Callable[[], int],
        approval: str,
        *,
        plan: SwitchPlan | None = None,
    ) -> int:
        if step in MANUAL and not fullmatch("[a-f0-9]{64}", approval):
            raise ValueError("Missing manual approval digest")
        self._bind_run()
        if any(self._count(required) is None for required in DEPENDENCIES[step]):
            raise ValueError("Incomplete restore prerequisites")
        self._bind_approval(step, approval, plan)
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

    def _bind_approval(self, step: RestoreStep, approval: str, plan: SwitchPlan | None) -> None:
        if step == RestoreStep.SWITCH:
            if plan is None:
                raise ValueError("Missing switch plan")
            self.evidence.bind("switch/approval", plan.fields(approval))
        elif step in MANUAL:
            self.evidence.bind(f"{step}/approval", {"digest": approval})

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
