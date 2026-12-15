from datetime import datetime, timedelta

from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import BATCH_PREFIX
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.manifest_admission import extend_closed_manifest
from invoicing.application.batches.batch_counters import counts, counts_are_final
from invoicing.application.due_index import (
    DUE_ATTRIBUTES,
    DUE_PARTITION,
    DUE_TIME,
    due_shard,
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

CHECK_INTERVAL = timedelta(minutes=5)
RENEW_INTERVAL = timedelta(days=80)
RENEW_AT = "renewAt"
CLOSED_AT = "closedAt"


def schedule_batch(
    environment: FiscalEnvironment, batch_id: str, at: datetime
) -> dict[str, StateValue]:
    return {
        DUE_PARTITION: due_shard(environment, batch_id),
        DUE_TIME: epoch_ms(at + CHECK_INTERVAL),
        RENEW_AT: epoch_ms(at + RENEW_INTERVAL),
    }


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
        try:
            self._store.transact((StatePatch(key, changes, (expected,)),))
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
            return StateChanges(
                assign={CLOSED_AT: now.isoformat()}, remove=DUE_ATTRIBUTES | {RENEW_AT}
            )
        return StateChanges(assign=updates)
