from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps
from unittest.mock import Mock, call, patch

import pytest
from aws_lambda_powertools.metrics import MetricUnit

from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_journal import AdmissionJournal, admission_prefix
from invoicing.application.admission.admission_records import (
    admission_state_key,
    batch_header_key,
    document_header_key,
)
from invoicing.application.admission.admission_sweep import AdmissionSweep
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.retention_window import terminal_fields
from invoicing.composition import admission_sweep
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_unavailable import ObjectUnavailable
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_invoice_admission import SCOPE
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

pytestmark = pytest.mark.arch("§7.4 §7.5 §13")
START = datetime(2026, 1, 1, tzinfo=UTC)
OWNER = "synthetic"
RESOURCE = "resource"


def _sweep(objects: MemoryObjectStore, store: MemoryStateStore, day: int) -> None:
    worker = AdmissionSweep(objects, store, START + timedelta(days=day, seconds=1))
    marker = worker.scan(SCOPE.environment, "", lambda: False)
    assert marker
    assert worker.scan(SCOPE.environment, marker, lambda: True) is None


@pytest.mark.parametrize(
    ("scenario", "last"),
    [
        ("normal", 97),
        ("historical", 186),
        ("missing", 126),
        ("stalled", 126),
        ("batch", 205),
        ("abandoned-anchor", 97),
        ("abandoned-decision", 110),
        ("superseded", 110),
        ("inactive-owner", 126),
    ],
)
def test_admission_sweep_preserves_the_final_window_and_deletes_versions(
    scenario: str, last: int
) -> None:
    objects = MemoryObjectStore()
    state = MemoryStateStore()
    path = admission_prefix(SCOPE.target, OWNER)
    expiry = START + timedelta(days=97)
    key = path + "/anchor.json"
    obsolete = objects.put_if_absent(key, b"{}", retain_until=expiry)
    objects.mark_deleted(key)
    current = objects.put_if_absent(key, dumps({"id": RESOURCE}).encode(), retain_until=expiry)
    decision = AdmissionDecision(DecisionOutcome.COMMITTED, RESOURCE, "hash", START)
    if scenario in ("abandoned-decision", "superseded"):
        outcome = (
            DecisionOutcome.ABANDONED
            if scenario == "abandoned-decision"
            else DecisionOutcome.SUPERSEDED
        )
        decision = AdmissionDecision(outcome, "winner", decided_at=START + timedelta(days=20))
    if scenario != "abandoned-anchor":
        AdmissionJournal(objects, MemoryClock(START)).record(SCOPE.target, OWNER, decision)
    assert len(objects.retention) == (2 if scenario == "abandoned-anchor" else 3) and set(
        objects.retention.values()
    ) == {expiry}
    batch = scenario == "batch"
    scope = {"issuerId": SCOPE.issuer_id, "fiscalEnvironment": SCOPE.environment}
    owner = StateItem(
        admission_state_key(OWNER),
        {
            **scope,
            "state": "PENDING" if scenario == "inactive-owner" else "ACTIVE",
            "operation": "BATCH" if batch else "INVOICE",
            "resourceId": RESOURCE,
        },
    )
    state.transact((StatePut(owner),))
    status = FiscalStatus.ACCEPTED if scenario in ("stalled", "batch") else FiscalStatus.AUTHORIZED
    fields = terminal_fields(status, START) if scenario != "historical" else {}
    header = StateItem(
        (batch_header_key if batch else document_header_key)(RESOURCE),
        {**scope, "fiscalStatus": status, **fields},
    )
    if scenario != "missing":
        state.transact((StatePut(header),))
    _sweep(objects, state, 96)
    if batch:
        closed = replace(
            header,
            attributes={**header.attributes, "closedAt": (START + timedelta(days=115)).isoformat()},
        )
        state.transact((StatePut(closed),))
        _sweep(objects, state, 116)
    assert objects.retention[current] >= START + timedelta(days=last)
    if scenario in ("missing", "stalled", "inactive-owner"):
        _sweep(objects, state, last)
        assert objects.retention[obsolete] > START + timedelta(days=last)
        return
    _sweep(objects, state, last - 1)
    assert objects.get(key) is not None
    _sweep(objects, state, last)
    assert not tuple(objects.versions("admissions/"))
    assert objects.get(key) is None and objects.get(key, version_id=obsolete.version_id) is None


def test_admission_sweep_isolates_an_unexpected_object(caplog: pytest.LogCaptureFixture) -> None:
    objects = MemoryObjectStore()
    observer = RecordingTransitionObserver()
    expiry = START + timedelta(days=97)
    first, middle, last = (
        admission_prefix(SCOPE.target, owner) for owner in ("alpha", "beta", "gamma")
    )
    keys = (
        first + "/anchor.json",
        middle + "/anchor.json",
        middle + "/decision.json",
        middle + "/unexpected",
        last + "/anchor.json",
    )
    tuple(map(lambda key: objects.put_if_absent(key, b"{}", retain_until=expiry), keys))
    worker = AdmissionSweep(objects, MemoryStateStore(), expiry, observer)

    assert worker.scan(SCOPE.environment, "", lambda: True) is None
    assert [version.reference.key for version in objects.versions("admissions/")] == list(keys[1:4])
    assert observer.metrics == ["AdmissionSweepFailure"]
    (failure,) = (record for record in caplog.records if record.msg == "admission_sweep_failure")
    assert vars(failure)["pathHash"] == sha256(middle.encode()).hexdigest()[:12]
    assert vars(failure)["error_type"] == "ValueError"
    assert middle not in caplog.text and "Unexpected admission object" not in caplog.text


def test_admission_sweep_reports_deleted_and_extended_versions() -> None:
    objects = MemoryObjectStore()
    clock = MemoryClock(START)
    expiry = START + timedelta(days=97)
    objects.put_if_absent(
        admission_prefix(SCOPE.target, "old") + "/anchor.json", b"{}", retain_until=expiry
    )
    AdmissionJournal(objects, clock).record(
        SCOPE.target, OWNER, AdmissionDecision(DecisionOutcome.COMMITTED, RESOURCE, "hash", START)
    )
    clock.advance(timedelta(days=98))
    runtime = Mock(clock=clock, store=MemoryStateStore(), environment=SCOPE.environment)
    runtime.objects.return_value = objects
    context = Mock()
    context.get_remaining_time_in_millis.return_value = 60000
    with patch.object(admission_sweep, "Runtime", return_value=runtime):
        admission_sweep.handler({}, context)
        admission_sweep.handler({}, context)

    assert runtime.observer.publish.call_args_list == [
        call("AdmissionVersionsDeleted", 1, MetricUnit.Count),
        call("AdmissionRetentionExtended", 1, MetricUnit.Count),
        call("AdmissionVersionsDeleted", 0, MetricUnit.Count),
        call("AdmissionRetentionExtended", 0, MetricUnit.Count),
    ]


def test_admission_sweep_counts_only_confirmed_deletions() -> None:
    objects = MemoryObjectStore()
    state = MemoryStateStore()
    observer = RecordingTransitionObserver()
    expiry = START + timedelta(days=97)
    prefix = admission_prefix(SCOPE.target, OWNER)
    objects.put_if_absent(prefix + "/anchor.json", b"{}", retain_until=expiry)
    AdmissionJournal(objects, MemoryClock(START)).record(
        SCOPE.target, OWNER, AdmissionDecision(DecisionOutcome.ABANDONED, decided_at=START)
    )
    delete = objects.delete_version

    def fail_on_decision(reference: ObjectRef) -> None:
        if reference.key == prefix + "/decision.json":
            raise ObjectUnavailable()
        delete(reference)

    sweep = AdmissionSweep(objects, state, expiry, observer)
    with patch.object(objects, "delete_version", side_effect=fail_on_decision):
        assert sweep.scan(SCOPE.environment, "", lambda: True) is None
    assert sweep.deleted == 1
    assert observer.metrics == ["AdmissionSweepFailure"]
    assert [version.reference.key for version in objects.versions(prefix)] == [
        prefix + "/decision.json"
    ]

    retry = AdmissionSweep(objects, state, expiry, observer)
    assert retry.scan(SCOPE.environment, "", lambda: True) is None
    assert retry.deleted == 1
    assert not tuple(objects.versions(prefix))
    assert observer.metrics == ["AdmissionSweepFailure"]
