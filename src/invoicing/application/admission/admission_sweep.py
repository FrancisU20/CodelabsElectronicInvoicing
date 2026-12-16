from collections import deque
from collections.abc import Callable
from datetime import datetime
from itertools import groupby, takewhile
from pathlib import PurePosixPath

from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import (
    admission_state_key,
    batch_header_key,
    document_header_key,
)
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.batch_request import BATCH_OPERATION
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.retention_window import (
    FINAL_AT,
    FINAL_RETENTION,
    RENEWAL,
    SCAN_AGE,
)
from invoicing.application.batch_counters import TERMINAL_STATES
from invoicing.application.reconcile_failure import isolate_record
from invoicing.domain.states.admission_record_state import AdmissionRecordState
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.objects.object_version import ObjectVersion
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateStore

OBSERVED = "retentionObservedAt"


class AdmissionSweep:
    def __init__(
        self,
        objects: ObjectStore,
        store: StateStore,
        now: datetime,
        observer: TransitionObserver | None = None,
    ) -> None:
        self._objects = objects
        self._store = store
        self._now = now
        self._observer = observer
        self.deleted = 0
        self.extended = 0

    def scan(
        self, environment: FiscalEnvironment, after: str, available: Callable[[], bool]
    ) -> str | None:
        prefix = f"admissions/{environment}/"
        if after and not after.startswith(prefix):
            raise ValueError("Foreign sweep cursor")
        groups = groupby(
            self._objects.versions(prefix, after),
            lambda version: version.reference.key.rpartition("/")[0],
        )
        resume = None

        def process(group: tuple[str, tuple[ObjectVersion, ...]]) -> bool:
            nonlocal resume
            path, versions = group
            if not available():
                resume = path + "/"
                return False
            if all(version.created <= self._now - SCAN_AGE for version in versions):
                isolate_record(
                    path, self._observer, lambda: self._review(path, environment, versions)
                )
            return True

        deque(takewhile(process, ((path, tuple(entries)) for path, entries in groups)), maxlen=0)
        return resume

    def _review(
        self, path: str, environment: FiscalEnvironment, versions: tuple[ObjectVersion, ...]
    ) -> None:
        _, _, issuer, owner = path.split("/")
        names = {PurePosixPath(entry.reference.key).name for entry in versions}
        if not names <= {"anchor.json", "decision.json"}:
            raise ValueError("Unexpected admission object")
        final: datetime | None
        if "decision.json" not in names:
            final = max(entry.created for entry in versions)
        else:
            final = self._final(AdmissionTarget(issuer, environment), owner, versions)
        until = final + FINAL_RETENTION if final else self._now + RENEWAL
        if until > self._now:
            deque(map(lambda entry: self._extend(entry, until), versions), maxlen=0)
            return
        if any(
            (self._objects.protected_until(entry.reference) or until) > self._now
            for entry in versions
        ):
            return
        deque(map(self._delete, versions), maxlen=0)

    def _extend(self, entry: ObjectVersion, until: datetime) -> None:
        if self._objects.extend_retention(entry.reference, until):
            self.extended += 1

    def _delete(self, entry: ObjectVersion) -> None:
        self._objects.delete_version(entry.reference)
        self.deleted += 1

    def _final(
        self, target: AdmissionTarget, owner: str, versions: tuple[ObjectVersion, ...]
    ) -> datetime | None:
        decision = AdmissionJournal(self._objects).decision(target, owner)
        if decision is None:
            return None
        if decision.outcome != DecisionOutcome.COMMITTED:
            return decision.decided_at or max(entry.created for entry in versions)
        admission = self._store.get_strong(admission_state_key(owner))
        if not admission or not decision.document_id:
            return None
        fields = admission.attributes
        if (
            fields.get("resourceId") != decision.document_id
            or fields.get("issuerId") != target.issuer_id
            or fields.get("fiscalEnvironment") != target.environment
            or fields.get("state") != AdmissionRecordState.ACTIVE
        ):
            return None
        batch = fields.get("operation") == BATCH_OPERATION
        key = batch_header_key if batch else document_header_key
        header = self._store.get_strong(key(decision.document_id))
        if (
            not header
            or header.attributes.get("issuerId") != target.issuer_id
            or header.attributes.get("fiscalEnvironment") != target.environment
        ):
            return None
        return self._terminal(header, admission, batch)

    def _terminal(self, header: StateItem, admission: StateItem, batch: bool) -> datetime | None:
        fields = header.attributes
        if (
            not batch
            and not fields.get("closedWithoutCorrection")
            and fields.get("fiscalStatus") not in TERMINAL_STATES
        ):
            return None
        stamp = fields.get("closedAt" if batch else FINAL_AT)
        if isinstance(stamp, str):
            return datetime.fromisoformat(stamp)
        if batch:
            return None
        previous = admission.attributes.get(OBSERVED)
        if isinstance(previous, str):
            return datetime.fromisoformat(previous)
        initial = StateChanges(assign={OBSERVED: self._now.isoformat()})
        self._store.transact(
            (
                StatePatch(
                    admission.key,
                    initial,
                    (StateCondition(item_exists=True, absent=frozenset({OBSERVED})),),
                ),
            )
        )
        return self._now
