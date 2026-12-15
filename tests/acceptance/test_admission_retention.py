from dataclasses import replace
from datetime import UTC, datetime, timedelta
from json import dumps

import pytest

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
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_invoice_admission import SCOPE
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore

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
    [("normal", 97), ("historical", 186), ("missing", 126), ("stalled", 126), ("batch", 205)],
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
    AdmissionJournal(objects, MemoryClock(START)).record(SCOPE.target, OWNER, decision)
    assert len(objects.retention) == 3 and set(objects.retention.values()) == {expiry}
    batch = scenario == "batch"
    scope = {"issuerId": SCOPE.issuer_id, "fiscalEnvironment": SCOPE.environment}
    owner = StateItem(
        admission_state_key(OWNER),
        {
            **scope,
            "state": "ACTIVE",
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
    if scenario in ("missing", "stalled"):
        _sweep(objects, state, last)
        assert objects.retention[obsolete] > START + timedelta(days=last)
        return
    _sweep(objects, state, last - 1)
    assert objects.get(key) is not None
    _sweep(objects, state, last)
    assert not tuple(objects.versions("admissions/"))
    assert objects.get(key) is None and objects.get(key, version_id=obsolete.version_id) is None
