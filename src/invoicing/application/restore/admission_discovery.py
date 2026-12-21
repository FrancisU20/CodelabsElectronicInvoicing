from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from itertools import batched, starmap
from json import loads
from operator import attrgetter

from invoicing.application.admission.admission_error import AdmissionError
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.document_actions.cancellation_rules import (
    CANCELLATION_RESULT_CONFLICT,
    DOCUMENT_HAS_CREDIT_NOTES,
    DOCUMENT_HAS_DEBIT_NOTES,
)
from invoicing.application.restore.object_pages import object_pages
from invoicing.application.restore.plan_line import PlanLine
from invoicing.application.restore.restore_orchestrator import RestoreOrchestrator
from invoicing.application.restore.restore_run import RestoreRun
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.domain.hashing.canonical_json import canonical_json_bytes
from invoicing.ports.objects.listing_view import ListingView
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed

OVERLAP = timedelta(minutes=5)
CLOCK_MARGIN = timedelta(minutes=10)
ISSUER_WORKERS = 4
PAGE_SIZE = 1000
CHUNK_SIZE = 1000
DECISION = "/decision.json"

type ApplyAdmission = Callable[[AdmissionTarget, PlanLine], None]


class AdmissionDiscovery:
    def __init__(self, objects: ObjectStore, run: RestoreRun) -> None:
        self._objects = objects
        self._run = run
        self._journal = AdmissionJournal(objects)
        self._root = f"admissions/{run.environment}/"
        self._index = run.prefix + "inventory/issuers.json"

    def discover(self, restore: RestoreOrchestrator) -> int:
        if restore.run != self._run:
            raise ValueError("Unexpected discovery run")
        return restore.execute(RestoreStep.INVENTORY, self._discover)

    def apply(self, restore: RestoreOrchestrator, operation: ApplyAdmission) -> int:
        if restore.run != self._run:
            raise ValueError("Unexpected recovery run")
        return restore.execute(
            RestoreStep.ADMISSIONS, lambda: self._apply(operation, RestoreStep.ADMISSIONS)
        )

    def verify_owners(self, restore: RestoreOrchestrator, verify: ApplyAdmission) -> int:
        if restore.run != self._run:
            raise ValueError("Unexpected recovery run")
        return restore.execute(RestoreStep.OWNERS, lambda: self._apply(verify, RestoreStep.OWNERS))

    def restore_references(self, restore: RestoreOrchestrator, operation: ApplyAdmission) -> int:
        if restore.run != self._run:
            raise ValueError("Unexpected recovery run")
        return restore.execute(
            RestoreStep.REFERENCES, lambda: self._apply(operation, RestoreStep.REFERENCES)
        )

    def _issuers(self) -> tuple[str, ...]:
        return tuple(
            prefix.removeprefix(self._root).removesuffix("/")
            for page in object_pages(self._objects, self._root, PAGE_SIZE, ListingView.PREFIXES)
            for prefix in page.prefixes
        )

    def _decisions(self, issuer: str) -> Iterator[tuple[str, datetime]]:
        return (
            (key, modified)
            for page in object_pages(
                self._objects, f"{self._root}{issuer}/", PAGE_SIZE, ListingView.MODIFIED
            )
            for key, modified in page.modified.items()
            if key.endswith(DECISION)
        )

    def _discover(self) -> int:
        issuers = self._issuers()
        with ThreadPoolExecutor(max_workers=ISSUER_WORKERS) as pool:
            counts = dict(zip(issuers, pool.map(self._plan, issuers), strict=True))
            self._bind(
                self._index,
                canonical_json_bytes(
                    {issuer: [total, planned] for issuer, (total, planned) in counts.items()}
                ),
            )
            second = self._issuers()
            if issuers != second or any(
                expected[0] != actual
                for expected, actual in zip(
                    counts.values(), pool.map(self._count, second), strict=True
                )
            ):
                raise ValueError("Admission inventory changed during freeze")
        return sum(planned for _, planned in counts.values())

    def _count(self, issuer: str) -> int:
        return sum(1 for _ in self._decisions(issuer))

    def _plan(self, issuer: str) -> tuple[int, int]:
        target = AdmissionTarget(issuer, self._run.environment)
        cutoff = self._run.point - OVERLAP
        total = 0

        def eligible(entry: tuple[str, datetime]) -> bool:
            nonlocal total
            total += 1
            return entry[1] >= cutoff - CLOCK_MARGIN

        candidates = filter(eligible, self._decisions(issuer))
        lines = sorted(
            (line for key, _ in candidates if (line := self._line(target, key, cutoff))),
            key=attrgetter("at", "admission_key"),
        )

        def write(chunk: tuple[int, tuple[PlanLine, ...]]) -> None:
            number, entries = chunk
            self._bind(
                self._chunk_key(issuer, number), b"".join(line.encode() + b"\n" for line in entries)
            )

        tuple(map(write, enumerate(batched(lines, CHUNK_SIZE), 1)))
        return total, len(lines)

    def _line(self, target: AdmissionTarget, key: str, cutoff: datetime) -> PlanLine | None:
        owner = key.removeprefix(f"{self._root}{target.issuer_id}/").removesuffix(DECISION)
        if not owner or "/" in owner:
            raise ValueError("Malformed decision key")
        decision = self._journal.decision(target, owner)
        if decision is None:
            raise ValueError("Missing listed decision")
        if decision.outcome != DecisionOutcome.COMMITTED:
            return None
        if not decision.decided_at or not decision.document_id or not decision.digest:
            raise ValueError("Incomplete admission decision")
        if decision.decided_at < cutoff:
            return None
        return PlanLine(
            key, owner, decision.decided_at.astimezone(UTC), decision.document_id, decision.digest
        )

    def _bind(self, key: str, content: bytes) -> None:
        try:
            self._objects.put_if_absent(key, content)
        except PreconditionFailed:
            if self._required(key) != content:
                raise ValueError("Conflicting restore plan") from None

    def _required(self, key: str) -> bytes:
        stored = self._objects.get(key)
        if not stored:
            raise ValueError("Missing restore plan")
        return stored.content

    def _chunk_key(self, issuer: str, number: int) -> str:
        return f"{self._run.prefix}{issuer}/plan-{number:04d}.jsonl"

    def _apply(self, operation: ApplyAdmission, step: RestoreStep) -> int:
        roster = loads(self._required(self._index))
        if not isinstance(roster, dict):
            raise ValueError("Invalid restore roster")

        def resume(issuer: str) -> int:
            match roster[issuer]:
                case [int(total), int(size)] if 0 <= size <= total and issuer and "/" not in issuer:
                    if step == RestoreStep.REFERENCES:
                        return self._replay_references(issuer, size, operation)
                    return self._resume(
                        issuer, size, operation, verify_only=step == RestoreStep.OWNERS
                    )
            raise ValueError("Invalid restore counts")

        with ThreadPoolExecutor(max_workers=ISSUER_WORKERS) as pool:
            return sum(pool.map(resume, roster))

    def _replay_references(self, issuer: str, size: int, operation: ApplyAdmission) -> int:
        blocked_invoices: dict[str, tuple[AdmissionTarget, PlanLine]] = {}
        pending_results: dict[str, tuple[AdmissionTarget, PlanLine]] = {}

        def replay(target: AdmissionTarget, line: PlanLine) -> None:
            try:
                operation(target, line)
            except AdmissionError as failure:
                if failure.code == CANCELLATION_RESULT_CONFLICT:
                    deferred = pending_results
                elif failure.code in (DOCUMENT_HAS_CREDIT_NOTES, DOCUMENT_HAS_DEBIT_NOTES):
                    deferred = blocked_invoices
                else:
                    raise
                if line.document_id in deferred:
                    raise
                deferred[line.document_id] = target, line

        count = self._resume(issuer, size, replay, verify_only=True)
        ready = (
            entry for document, entry in pending_results.items() if document not in blocked_invoices
        )
        tuple(starmap(operation, ready))
        tuple(starmap(operation, blocked_invoices.values()))
        remaining = (
            entry for document, entry in pending_results.items() if document in blocked_invoices
        )
        tuple(starmap(operation, remaining))
        return count

    def _resume(
        self, issuer: str, size: int, operation: ApplyAdmission, *, verify_only: bool
    ) -> int:
        target = AdmissionTarget(issuer, self._run.environment)
        key = f"{self._run.prefix}{issuer}/cursor.json"
        cursor = self._objects.get(key)
        offset = loads(cursor.content) if cursor else 0
        if type(offset) is not int or not 0 <= offset <= size:
            raise ValueError("Invalid restore cursor")
        if verify_only and offset != size:
            raise ValueError("Incomplete admission cursor")
        offset = 0 if verify_only else offset

        def apply(position: int, content: bytes) -> None:
            nonlocal cursor
            line = PlanLine.read(content, f"{self._root}{issuer}/")
            if cursor is not None and not cursor.etag:
                raise ValueError("Missing cursor ETag")
            operation(target, line)
            if verify_only:
                return
            stamp = canonical_json_bytes(position)
            if cursor is None:
                self._objects.put_if_absent(key, stamp)
            else:
                self._objects.put_if_match(key, stamp, cursor.etag or "")
            cursor = self._objects.get(key)
            if not cursor or cursor.content != stamp:
                raise ValueError("Concurrent restore cursor")

        entries = enumerate(self._remaining(issuer, offset, size), offset + 1)
        tuple(starmap(apply, entries))
        return size

    def _remaining(self, issuer: str, offset: int, size: int) -> Iterator[bytes]:
        def chunk(start: int) -> list[bytes]:
            entries = self._required(self._chunk_key(issuer, start // CHUNK_SIZE + 1)).splitlines()
            if len(entries) != min(CHUNK_SIZE, size - start):
                raise ValueError("Incorrect restore chunk length")
            return entries[max(offset - start, 0) :]

        starts = range(offset - offset % CHUNK_SIZE, size, CHUNK_SIZE)
        return (line for start in starts for line in chunk(start))
