from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from functools import reduce
from itertools import chain

from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import (
    admission_state_key,
    batch_header_key,
    batch_reference_key,
)
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.batch_capacity import (
    BATCH_LIMIT,
    CAPACITY_REVISION,
    OPEN_BATCHES,
    PENDING_ROWS,
    ROW_LIMIT,
    capacity_key,
)
from invoicing.application.admission.batch_request import BATCH_OPERATION
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.retention_window import FINAL_RETENTION
from invoicing.application.batch_counters import ROW_STATE, TERMINAL_STATES, counts, terminal_count
from invoicing.application.batches.batch_lifecycle import CLOSED_AT
from invoicing.application.batches.batch_queries import ITEM_PREFIX
from invoicing.application.feed.feed_keys import PAGE_LIMIT
from invoicing.domain.batch_row import CANONICAL_ULID, row_document_id
from invoicing.domain.states.admission_record_state import AdmissionRecordState
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore

REFERENCE_END = "BATCHREF$"


@dataclass(frozen=True, slots=True)
class BatchCapacityCutover:
    store: StateStore
    journal: AdmissionJournal
    target: AdmissionTarget
    clock: Clock

    def __post_init__(self) -> None:
        if self.target.environment != FiscalEnvironment.CERTIFICATION or not self.target.issuer_id:
            raise ValueError("Expected a certification issuer")

    def seed(self) -> StatePut:
        record = StateItem(
            capacity_key(self.target),
            {ROW_LIMIT: 0, BATCH_LIMIT: 0, PENDING_ROWS: 0, OPEN_BATCHES: 0, CAPACITY_REVISION: 0},
        )
        return StatePut(record, (StateCondition(item_exists=False),))

    def suspend(self) -> StatePatch:
        revision = self._revision(require_suspended=False)
        condition = StateCondition(equal={CAPACITY_REVISION: revision})
        changes = StateChanges(
            assign={ROW_LIMIT: 0, BATCH_LIMIT: 0}, increment={CAPACITY_REVISION: 1}
        )
        return StatePatch(capacity_key(self.target), changes, (condition,))

    def activate(self, *, row_limit: int, batch_limit: int) -> StatePatch:
        if (
            type(row_limit) is not int
            or type(batch_limit) is not int
            or min(row_limit, batch_limit) < 1
        ):
            raise ValueError("Expected positive bulk limits")
        if (
            not self.store.isolate_bulk
            or self.store.bulk_groups.group(self.target.issuer_id) is None
        ):
            raise ValueError("Missing issuer recovery group")
        revision = self._revision(require_suspended=True)
        pending, opened = self.inventory()
        condition = StateCondition(
            equal={CAPACITY_REVISION: revision, ROW_LIMIT: 0, BATCH_LIMIT: 0}
        )
        changes = StateChanges(
            assign={
                PENDING_ROWS: pending,
                OPEN_BATCHES: opened,
                ROW_LIMIT: row_limit,
                BATCH_LIMIT: batch_limit,
            },
            increment={CAPACITY_REVISION: 1},
        )
        return StatePatch(capacity_key(self.target), changes, (condition,))

    def _revision(self, *, require_suspended: bool) -> int:
        ledger = self.store.get_strong(capacity_key(self.target))
        fields = ledger.attributes if ledger else {}
        revision = fields.get(CAPACITY_REVISION)
        limits = (fields.get(ROW_LIMIT), fields.get(BATCH_LIMIT))
        suspended = limits == (0, 0)
        if (
            type(revision) is not int
            or revision < 0
            or not all(type(limit) is int and limit >= 0 for limit in limits)
            or (not suspended and (require_suspended or 0 in limits))
        ):
            raise ValueError("Unexpected bulk capacity phase")
        return revision

    def inventory(self) -> tuple[int, int]:
        reference = batch_reference_key(self.target, "")
        bounds = StateRange(reference.partition_key, reference.sort_key, REFERENCE_END)

        def include(balance: tuple[int, int], reference: StateItem) -> tuple[int, int]:
            pending, opened = balance
            rows, active = self._batch(reference)
            return pending + rows, opened + active

        return reduce(include, self._records(bounds), (0, 0))

    def _records(self, bounds: StateRange) -> Iterator[StateItem]:
        cursor: str | None = None
        complete = False

        def advance() -> tuple[StateItem, ...] | None:
            nonlocal cursor, complete
            if complete:
                return None
            page = self.store.query_strong(bounds, limit=PAGE_LIMIT, after=cursor)
            following = page.next_sort_key
            if following is not None and following <= (cursor or ""):
                raise ValueError("Non-advancing capacity cursor")
            cursor = following
            complete = cursor is None
            return page.items

        return chain.from_iterable(iter(advance, None))

    def _batch(self, reference: StateItem) -> tuple[int, int]:
        fields = reference.attributes
        identifier = fields.get("resourceId")
        owner = fields.get("ownerAdmissionKey")
        if (
            not isinstance(identifier, str)
            or not CANONICAL_ULID.fullmatch(identifier)
            or not isinstance(owner, str)
            or not owner
        ):
            raise ValueError("Missing batch owner")
        header = self.store.get_strong(batch_header_key(identifier))
        if header is None:
            raise ValueError("Missing batch header")
        self._verify(reference, header, owner)
        return self._balance(header, identifier)

    def _balance(self, header: StateItem, identifier: str) -> tuple[int, int]:
        total = header.attributes.get("rowCount")
        imported = header.attributes.get("importedThrough")
        if (
            type(total) is not int
            or type(imported) is not int
            or not 0 <= imported <= total
            or total < 1
        ):
            raise ValueError("Invalid batch size")
        rows = self._rows(identifier, total)
        if sum(rows.values()) < imported or rows != Counter(counts(self.store, identifier)):
            raise ValueError("Inconsistent batch counters")
        closed = CLOSED_AT in header.attributes
        if closed and imported != total:
            raise ValueError("Invalid batch closure")
        return total - terminal_count(rows), int(not closed)

    def _verify(self, reference: StateItem, header: StateItem, owner: str) -> None:
        fields = header.attributes
        external = fields.get("batchExternalId")
        if (
            fields.get("issuerId") != self.target.issuer_id
            or fields.get("fiscalEnvironment") != self.target.environment
            or fields.get("admissionKey") != owner
            or not isinstance(external, str)
            or not external
            or batch_reference_key(self.target, external) != reference.key
        ):
            raise ValueError("Mismatched batch reference")
        state = reference.attributes.get("state")
        expected = {
            ReservationState.RESERVED: FiscalStatus.ADMISSION_PENDING,
            ReservationState.ACTIVE: FiscalStatus.ACCEPTED,
        }
        if (
            not isinstance(state, str)
            or state not in expected
            or fields.get("fiscalStatus") != expected[ReservationState(state)]
        ):
            raise ValueError("Inconsistent batch ownership")
        self._decision(reference, owner, self._expired(header))

    def _expired(self, header: StateItem) -> bool:
        if CLOSED_AT not in header.attributes:
            return False
        stamp = header.attributes[CLOSED_AT]
        if (
            not isinstance(stamp, str)
            or header.attributes.get("fiscalStatus") != FiscalStatus.ACCEPTED
        ):
            raise ValueError("Invalid batch closure")
        closed = datetime.fromisoformat(stamp)
        now = self.clock.now()
        if closed.tzinfo is None or closed > now:
            raise ValueError("Invalid batch closure time")
        return now >= closed + FINAL_RETENTION

    def _decision(self, reference: StateItem, owner: str, expired: bool) -> None:
        decision = self.journal.decision(self.target, owner)
        if decision is None and (
            expired or reference.attributes["state"] == ReservationState.RESERVED
        ):
            self._require_admission(reference, owner)
            return
        if (
            decision is None
            or decision.outcome != DecisionOutcome.COMMITTED
            or decision.document_id != reference.attributes.get("resourceId")
            or not decision.digest
            or decision.digest != reference.attributes.get("payloadHash")
        ):
            raise ValueError("Mismatched batch decision")

    def _require_admission(self, reference: StateItem, owner: str) -> None:
        admission = self.store.get_strong(admission_state_key(owner))
        fields = admission.attributes if admission else {}
        active = reference.attributes["state"] == ReservationState.ACTIVE
        expected = AdmissionRecordState.ACTIVE if active else AdmissionRecordState.PENDING
        if (
            fields.get("resourceId") != reference.attributes["resourceId"]
            or fields.get("issuerId") != self.target.issuer_id
            or fields.get("fiscalEnvironment") != self.target.environment
            or fields.get("state") != expected
            or fields.get("operation") != BATCH_OPERATION
        ):
            raise ValueError("Mismatched capacity admission")

    def _rows(self, identifier: str, total: int) -> Counter[str]:
        partition = batch_header_key(identifier).partition_key
        bounds = StateRange(partition, ITEM_PREFIX, ITEM_PREFIX + "~")

        def status(entry: tuple[int, StateItem]) -> str:
            position, row = entry
            state = row.attributes.get(ROW_STATE)
            if (
                position > total
                or row.key.sort_key != f"{ITEM_PREFIX}{position:05d}"
                or row.attributes.get("documentId") != row_document_id(identifier, position)
                or not isinstance(state, str)
                or state not in TERMINAL_STATES
                and state not in FiscalStatus
            ):
                raise ValueError("Invalid batch row")
            return state

        return Counter(map(status, enumerate(self._records(bounds), start=1)))
