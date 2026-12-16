from datetime import timedelta
from json import loads
from unittest.mock import patch

import pytest

from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.restore.admission_discovery import AdmissionDiscovery
from invoicing.application.restore.plan_line import PlanLine
from invoicing.application.restore.restore_orchestrator import RestoreOrchestrator
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.ports.objects.listing_view import ListingView
from invoicing.ports.objects.object_page import ObjectPage
from invoicing.ports.precondition_failed import PreconditionFailed
from tests.acceptance.test_restore_orchestrator import APPROVAL, CONTROL, POINT, PROOF, RUN
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_control_params import MemoryControlParams
from tests.fakes.memory_object_store import MemoryObjectStore

pytestmark = pytest.mark.arch("§4.1 §6.2 §7.4.3")
TARGET = AdmissionTarget("issuer-a", RUN.environment)
PREFIX = f"{RUN.prefix}{TARGET.issuer_id}/"
MODULE = "invoicing.application.restore.admission_discovery"


def _frozen(objects: MemoryObjectStore) -> RestoreOrchestrator:
    worker = RestoreOrchestrator(
        RUN, objects, MemoryControlParams(CONTROL), MemoryClock(POINT + timedelta(minutes=1))
    )
    worker.freeze(PROOF, APPROVAL)
    return worker


def _record(objects: MemoryObjectStore, key: str, age: int = 5, modified: int = 15) -> None:
    journal = AdmissionJournal(objects, MemoryClock(POINT - timedelta(minutes=modified)))
    decision = AdmissionDecision(
        DecisionOutcome.COMMITTED, key, "a" * 64, POINT - timedelta(minutes=age)
    )
    journal.record(TARGET, key, decision)


def test_restore_discovers_committed_windows_and_restarts_with_conditional_cursor() -> None:
    objects = MemoryObjectStore()
    restore = _frozen(objects)
    _record(objects, "alpha", age=1)
    _record(objects, "delta")
    _record(objects, "beta")
    _record(objects, "old", age=6)
    _record(objects, "outside", modified=16)
    journal = AdmissionJournal(objects, MemoryClock(POINT))
    journal.record(TARGET, "discard", AdmissionDecision(DecisionOutcome.ABANDONED))
    journal.record(
        AdmissionTarget("issuer-b", RUN.environment),
        "lost",
        AdmissionDecision(DecisionOutcome.SUPERSEDED, "winner"),
    )
    worker = AdmissionDiscovery(objects, RUN)
    with patch(MODULE + ".PAGE_SIZE", 1), patch(MODULE + ".CHUNK_SIZE", 2):
        assert worker.discover(restore) == 3
        plan = objects.get(PREFIX + "plan-0001.jsonl")
        assert plan and [loads(line)["admissionKey"] for line in plan.content.splitlines()] == [
            "beta",
            "delta",
        ]
        assert set(loads(plan.content.splitlines()[0])) == {
            "decisionKey",
            "admissionKey",
            "at",
            "documentId",
            "digest",
        }
        _restart(objects, restore, worker)


def _restart(
    objects: MemoryObjectStore, restore: RestoreOrchestrator, worker: AdmissionDiscovery
) -> None:
    processed: list[str] = []

    def interrupted(target: AdmissionTarget, line: PlanLine) -> None:
        assert target == TARGET
        processed.append(line.admission_key)
        if len(processed) == 2:
            raise InterruptedError()

    with pytest.raises(ValueError, match="prerequisites"):
        worker.apply(restore, interrupted)
    restore.execute(RestoreStep.TABLE, lambda: 1)
    restore.execute(RestoreStep.VALIDATE, lambda: 1, approval_digest=APPROVAL)
    with pytest.raises(InterruptedError):
        worker.apply(restore, interrupted)
    key = PREFIX + "cursor.json"
    first = objects.get(key)
    assert first and first.content == b"1" and first.etag
    restarted = AdmissionDiscovery(objects, RUN)
    assert restarted.apply(_frozen(objects), interrupted) == 3
    assert processed == ["beta", "delta", "delta", "alpha"]
    with pytest.raises(PreconditionFailed):
        objects.put_if_match(key, b"2", first.etag)
    final = objects.get(key)
    assert final and final.content == b"3"


def test_restore_inventory_rejects_a_count_change_during_freeze() -> None:
    objects = MemoryObjectStore()
    _record(objects, "first")
    restore = _frozen(objects)
    worker = AdmissionDiscovery(objects, RUN)

    read_page = objects.list_prefix

    def listing(
        prefix: str,
        *,
        limit: int,
        cursor: str | None = None,
        view: ListingView = ListingView.REFERENCES,
    ) -> ObjectPage:
        page = read_page(prefix, limit=limit, cursor=cursor, view=view)
        if view == ListingView.MODIFIED and len(page.modified) == 1:
            _record(objects, "new")
        return page

    with patch.object(objects, "list_prefix", listing), pytest.raises(ValueError, match="changed"):
        worker.discover(restore)
    assert not objects.get(RUN.prefix + "inventory/completed.json")
    with pytest.raises(ValueError, match="Conflicting restore plan"):
        worker.discover(restore)


def test_stale_enumerator_cannot_advance_the_restore_cursor() -> None:
    objects = MemoryObjectStore()
    restore = _frozen(objects)
    _record(objects, "first")
    _record(objects, "second")
    _record(objects, "third")
    stale = AdmissionDiscovery(objects, RUN)
    assert stale.discover(restore) == 3
    restore.execute(RestoreStep.TABLE, lambda: 1)
    restore.execute(RestoreStep.VALIDATE, lambda: 1, approval_digest=APPROVAL)
    key = PREFIX + "cursor.json"
    objects.put_if_absent(key, b"1")

    def advance(target: AdmissionTarget, line: PlanLine) -> None:
        assert target == TARGET and line.admission_key == "second"
        assert AdmissionDiscovery(objects, RUN).apply(restore, lambda _target, _line: None) == 3

    with pytest.raises(PreconditionFailed):
        stale.apply(restore, advance)
    current = objects.get(key)
    assert current and current.content == b"3"
