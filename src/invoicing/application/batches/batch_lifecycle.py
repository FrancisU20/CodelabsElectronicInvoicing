from datetime import datetime

from invoicing.application.admission.admission_journal import AdmissionJournal, admission_prefix
from invoicing.application.admission.admission_records import BATCH_PREFIX
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.batch_capacity import adjust
from invoicing.application.admission.manifest_admission import extend_closed_manifest
from invoicing.application.admission.retention_window import FINAL_RETENTION
from invoicing.application.batch_counters import counts, counts_are_final
from invoicing.application.batch_schedule import CHECK_INTERVAL, RENEW_AT, RENEW_INTERVAL
from invoicing.application.due_index import (
    DUE_ATTRIBUTES,
    DUE_TIME,
    epoch_ms,
)
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.state.state_value import StateValue

CLOSED_AT = "closedAt"


class BatchLifecycle:
    def __init__(self, store: StateStore, objects: ObjectStore, clock: Clock) -> None:
        self._store = store
        self._objects = objects
        self._clock = clock

    def reconcile(self, key: StateKey, environment: FiscalEnvironment) -> bool:
        header = self._store.get_strong(key)
        now = self._clock.now()
        if header is None or header.attributes.get("fiscalEnvironment") != environment:
            return False
        fields = header.attributes
        due = fields.get(DUE_TIME)
        if (
            type(due) is not int
            or due > epoch_ms(now)
            or CLOSED_AT in fields
            or fields.get("fiscalStatus") != FiscalStatus.ACCEPTED
        ):
            return False
        expected = StateCondition(
            equal={DUE_TIME: due, "fiscalEnvironment": environment}, absent=frozenset({CLOSED_AT})
        )
        changes = self._update(header, environment, now)
        operations: tuple[StatePatch, ...] = (StatePatch(key, changes, (expected,)),)
        if self._store.isolate_bulk and CLOSED_AT in changes.assign:
            target = AdmissionTarget(str(fields["issuerId"]), environment)
            operations += (adjust(target, batches=-1),)
        try:
            self._store.transact(operations)
        except PreconditionFailed:
            return False
        return True

    def _update(
        self, header: StateItem, environment: FiscalEnvironment, now: datetime
    ) -> StateChanges:
        fields = header.attributes
        batch = header.key.partition_key.removeprefix(BATCH_PREFIX)
        total = fields["rowCount"]
        closing = False
        imported = fields["importedThrough"]
        if type(imported) is int and type(total) is int and imported == total:
            totals = counts(self._store, batch)
            closing = counts_are_final(totals, imported, total)
        updates: dict[str, StateValue] = {DUE_TIME: epoch_ms(now + CHECK_INTERVAL)}
        renewal = fields[RENEW_AT]
        if closing or (type(renewal) is int and epoch_ms(now) >= renewal):
            target = AdmissionTarget(str(fields["issuerId"]), environment)
            payload = AdmissionJournal(self._objects).payload(
                target, str(fields["admissionKey"]), batch
            )
            extend_closed_manifest(self._objects, payload, now)
            updates[RENEW_AT] = epoch_ms(now + RENEW_INTERVAL)
        if closing:
            prefix = admission_prefix(
                AdmissionTarget(str(fields["issuerId"]), environment), str(fields["admissionKey"])
            )
            tuple(
                map(lambda name: self._extend(f"{prefix}/{name}.json", now), ("anchor", "decision"))
            )
            return StateChanges(
                assign={CLOSED_AT: now.isoformat()}, remove=DUE_ATTRIBUTES | {RENEW_AT}
            )
        return StateChanges(assign=updates)

    def _extend(self, key: str, now: datetime) -> None:
        stored = self._objects.get(key)
        if stored is None:
            raise ValueError("Missing batch admission")
        self._objects.extend_retention(stored.reference, now + FINAL_RETENTION)
