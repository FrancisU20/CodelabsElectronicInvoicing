from dataclasses import replace
from datetime import timedelta

import pytest

from invoicing.adapters.sri_soap.authorization_classifier import AuthorizationClassifier
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.document_effects import enqueue_turn
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.restore.erp_entry import ErpEntry
from invoicing.application.restore.erp_series import ErpSeries
from invoicing.application.restore.restore_orchestrator import RestoreOrchestrator
from invoicing.application.restore.restore_series import RECONCILED_RUN, RestoreSeries
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.application.restore.series_evidence import SeriesEvidence
from invoicing.application.restore.table_restore import TableRestore
from invoicing.application.series.grant_state import GrantState
from invoicing.domain.dispatch.return_code import ReturnCode
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation
from tests.acceptance.test_authorization_poller import _authorize_queue
from tests.acceptance.test_granted_series_turn import (
    NEXT,
    PREVIOUS,
    REVISION,
    _counter,
    _prepare,
    _release,
    _take_grant,
)
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_invoice_correction import _correct, _process_revision, _returned
from tests.acceptance.test_restore_orchestrator import APPROVAL, CONTROL, PROOF, RUN
from tests.acceptance.test_restore_table import SNAPSHOT, SOURCE
from tests.acceptance.test_series_turn import CUT, SERIES, SeriesTestRig
from tests.acceptance.test_sign_invoice import SigningTestRig
from tests.acceptance.test_soap_dispatch import rig as rig
from tests.fakes.authorized_document import authorize_received, authorizer, revision_xml, soap
from tests.fakes.authorized_document import entry as authorization_entry
from tests.fakes.memory_control_params import MemoryControlParams
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.memory_table_recovery import MemoryTableRecovery
from tests.fakes.soap_receiver import reception_sequence
from tests.integration.acceptance_stores import AcceptanceStores

pytestmark = pytest.mark.arch("§5.1 §7.2 §7.3 §7.4 §17 P-05")


def _restored(rig: SigningTestRig) -> tuple[SeriesTestRig, ErpSeries, RestoreSeries]:
    original = rig.series
    assert isinstance(original.state, MemoryStateStore)
    destination = MemoryStateStore()
    destination.transact(tuple(map(StatePut, original.state.snapshot())))
    identifier = _returned(rig)
    assert _correct(rig, identifier, "correction").status_code == 202
    entry = ErpEntry(
        DocumentProgress(SCOPE.target, identifier, REVISION), rig.access_key(identifier), 1
    )
    ledger = ErpSeries(SERIES, replace(CUT, sequential=PREVIOUS), (entry,))
    header = original.state.get_strong(document_header_key(identifier))
    index = original.state.get_strong(SERIES.number(PREVIOUS))
    assert header and index
    header.attributes.pop("accessKey")
    header.attributes["fiscalStatus"] = FiscalStatus.ACCEPTED
    destination.transact(
        (
            StatePut(header),
            StatePut(index),
        )
    )
    restored = SeriesTestRig(AcceptanceStores(destination, original.objects))
    evidence = SeriesEvidence(
        original.objects, rig.xml, authorizer(soap(entry.access_key)), AuthorizationClassifier()
    )
    return restored, ledger, RestoreSeries(destination, evidence)


def _references(restored: SeriesTestRig) -> RestoreOrchestrator:
    restored.clock.advance(timedelta(minutes=1))
    coordinator = RestoreOrchestrator(
        RUN, restored.objects, MemoryControlParams(CONTROL), restored.clock
    )
    coordinator.freeze(PROOF, APPROVAL)
    steps = (
        RestoreStep.TABLE,
        RestoreStep.VALIDATE,
        RestoreStep.INVENTORY,
        RestoreStep.ADMISSIONS,
        RestoreStep.OWNERS,
        RestoreStep.REFERENCES,
    )
    tuple(coordinator.execute(step, lambda: 1, approval_digest=APPROVAL) for step in steps)
    return coordinator


def test_restore_rebuilds_the_pending_correction_before_racing_the_next_turn(
    rig: SigningTestRig,
) -> None:
    restored, ledger, recovery = _restored(rig)
    entry = ledger.entries[0]
    identifier = entry.progress.identifier
    claim = restored.claims.read(SERIES.claim(PREVIOUS))
    coordinator = _references(restored)
    assert recovery.apply(coordinator, (ledger,)) == 1
    assert recovery.reconcile(RUN, ledger) == 1
    assert restored.attributes(SERIES.counter)[RECONCILED_RUN] == RUN.run_id.hex
    assert _counter(restored).frozen
    assert _counter(restored).next_number == NEXT and _counter(restored).last_date == CUT.issue_date
    assert restored.attributes(document_header_key(identifier))["accessKey"] == entry.access_key
    revision = StateKey(f"DOC#{identifier}", "REV#1")
    assert restored.attributes(revision) == rig.series.attributes(revision)
    assert restored.attributes(SERIES.grant(PREVIOUS, REVISION))["state"] == GrantState.PENDING
    assert not _prepare(restored, identifier, 1)
    _compete(restored, identifier)
    assert restored.claims.read(SERIES.claim(PREVIOUS)) == claim


def _compete(restored: SeriesTestRig, identifier: str) -> None:
    restored.state.transact(
        (StatePatch(SERIES.counter, StateChanges(assign={"frozen": False}), ()),)
    )
    following = restored.admit(NEXT)
    ordinary = _prepare(restored, following, 1)
    assert ordinary
    assert _take_grant(restored, identifier)
    with pytest.raises(PreconditionFailed):
        restored.state.transact(ordinary)
    assert _release(restored)
    assert _counter(restored).next_number == NEXT and _counter(restored).last_date == CUT.issue_date
    assert not _prepare(restored, identifier, 1)
    restored.state.transact(_prepare(restored, following, 1))
    assert _counter(restored).document_id == following


@pytest.mark.parametrize("missing", ["claim", "signature", "request", "receipt", "erp"])
def test_restore_does_not_qualify_a_series_without_last_dispatch_evidence(
    rig: SigningTestRig, missing: str
) -> None:
    restored, ledger, recovery = _restored(rig)
    objects = restored.objects
    assert isinstance(objects, MemoryObjectStore)
    entry = ledger.entries[0]
    revision = StateKey(f"DOC#{entry.progress.identifier}", "REV#1")
    prefix = f"attempts/{SCOPE.environment}/{SCOPE.issuer_id}/{entry.access_key}/"
    keys = tuple(record.key for record in objects.list_prefix(prefix, limit=10).objects)
    if missing == "erp":
        ledger = replace(ledger, cut=CUT)
    else:
        absent = {
            "claim": SERIES.claim(PREVIOUS),
            "signature": str(rig.series.attributes(revision)["signedKey"]),
            "request": next(key for key in keys if key.endswith(".request.json")),
            "receipt": next(key for key in keys if key.endswith(".result.json")),
        }
        objects.mark_deleted(absent[missing])
    with pytest.raises(ValueError):
        recovery.apply(_references(restored), (ledger,))
    assert _counter(restored).frozen and _counter(restored).next_number == PREVIOUS
    assert RECONCILED_RUN not in restored.attributes(SERIES.counter)
    assert restored.state.get_strong(SERIES.grant(PREVIOUS, REVISION)) is None


@pytest.mark.parametrize(
    "receipt",
    [
        SriReception(ReceptionStatus.RECEIVED),
        SriReception(
            ReceptionStatus.RETURNED,
            (ReturnCode.ACCESS_KEY_PROCESSING,),
            b"fixture-processing",
            processing_key_verified=True,
        ),
    ],
)
def test_restore_reconciles_an_already_authorized_correction_as_done(
    rig: SigningTestRig, receipt: SriReception
) -> None:
    restored, ledger, _ = _restored(rig)
    correction = replace(ledger.entries[0], sent_revision=REVISION)
    identifier = correction.progress.identifier
    _authorize_queue(rig)
    reception_sequence(rig, receipt)
    _process_revision(rig, identifier)
    assert rig.series.attributes(SERIES.grant(PREVIOUS, REVISION))["state"] == GrantState.DONE
    assert _counter(rig.series).next_number == NEXT
    authorize_received(rig, identifier, REVISION)
    key = correction.access_key
    reply = soap(key, authorization_entry(revision_xml(rig, key)))
    evidence = SeriesEvidence(
        restored.objects, rig.xml, authorizer(reply), AuthorizationClassifier()
    )
    recovery = RestoreSeries(restored.state, evidence)
    assert recovery.apply(_references(restored), (replace(ledger, entries=(correction,)),)) == 1
    assert restored.attributes(SERIES.grant(PREVIOUS, REVISION))["state"] == GrantState.DONE
    assert (
        restored.attributes(document_header_key(identifier))["fiscalStatus"]
        == FiscalStatus.AUTHORIZED
    )
    assert _counter(restored).next_number == NEXT


def test_completed_series_rejects_changed_erp_cut(rig: SigningTestRig) -> None:
    restored, ledger, recovery = _restored(rig)
    coordinator = _references(restored)
    assert recovery.apply(coordinator, (ledger,)) == 1
    changed = replace(ledger, cut=replace(ledger.cut, evidence="different-cut"))
    with pytest.raises(ValueError, match="Conflicting restore evidence"):
        recovery.apply(coordinator, (changed,))


@pytest.mark.parametrize(
    "quarantined,missing_target", [(False, False), (True, False), (True, True)]
)
def test_erp_must_cover_every_counter_outside_frozen_quarantine(
    rig: SigningTestRig, quarantined: bool, missing_target: bool
) -> None:
    restored, ledger, recovery = _restored(rig)
    assert isinstance(restored.state, MemoryStateStore)
    other = replace(SERIES, point="002")
    counter = StateItem(other.counter, {"frozen": quarantined})
    tables = MemoryTableRecovery(SOURCE, (*restored.state.snapshot(), SNAPSHOT, counter))
    excluded = frozenset({other}) if quarantined else frozenset()
    table = TableRestore(tables, SOURCE, RUN, excluded)
    worker = _validated_replay(restored, table)
    if not quarantined:
        with pytest.raises(ValueError, match="Incomplete ERP"):
            recovery.apply(worker, (ledger,))
        with pytest.raises(ValueError, match="prerequisites"):
            worker.execute(RestoreStep.DELIVERIES, lambda: 1)
        return
    before = restored.state.snapshot()
    if missing_target:
        assert isinstance(restored.objects, MemoryObjectStore)
        restored.objects.mark_deleted(RUN.prefix + "table/target.json")
        _require_blocked_replay(restored, recovery, ledger, worker)
        assert restored.state.snapshot() == before
        return
    assert recovery.apply(worker, (ledger,)) == 1
    assert restored.state.snapshot() == before
    assert worker.execute(RestoreStep.DELIVERIES, lambda: 1) == 1
    tables.restored.transact((StatePut(StateItem(other.counter, {"frozen": False})),))
    with pytest.raises(ValueError, match="freeze"):
        worker.validate_table(table, APPROVAL)


def _require_blocked_replay(
    restored: SeriesTestRig, recovery: RestoreSeries, ledger: ErpSeries, worker: RestoreOrchestrator
) -> None:
    with pytest.raises(ValueError, match="Missing recovery target"):
        recovery.apply(worker, (ledger,))
    resumed = RestoreOrchestrator(
        RUN, restored.objects, MemoryControlParams(CONTROL), restored.clock
    )
    with pytest.raises(ValueError, match="Missing recovery target"):
        recovery.apply(resumed, (ledger,))
    with pytest.raises(ValueError, match="Missing recovery target"):
        resumed.execute(RestoreStep.DELIVERIES, lambda: 1)


def _validated_replay(restored: SeriesTestRig, table: TableRestore) -> RestoreOrchestrator:
    restored.clock.advance(timedelta(minutes=1))
    worker = RestoreOrchestrator(
        RUN, restored.objects, MemoryControlParams(CONTROL), restored.clock
    )
    worker.freeze(PROOF, APPROVAL)
    worker.restore_table(table)
    worker.validate_table(table, APPROVAL)
    steps = (
        RestoreStep.INVENTORY,
        RestoreStep.ADMISSIONS,
        RestoreStep.OWNERS,
        RestoreStep.REFERENCES,
    )
    tuple(worker.execute(step, lambda: 1) for step in steps)
    return worker


def _published_previous_turn(rig: SigningTestRig) -> tuple[SeriesTestRig, StateKey, StateKey]:
    restored, ledger, recovery = _restored(rig)
    assert recovery.apply(_references(restored), (ledger,)) == 1
    entry = ledger.entries[0]
    earlier = replace(entry.progress, revision=entry.sent_revision)
    pending = enqueue_turn(earlier, restored.clock.now())
    restored.state.transact((pending,))
    assert restored.outbox.publish_pending(pending.key, SCOPE.environment)
    return restored, pending.key, document_header_key(earlier.identifier)


@pytest.mark.arch("§7.1 §7.4 P-05")
def test_restored_turn_finishes_only_the_superseded_revision(rig: SigningTestRig) -> None:
    restored, intent, header = _published_previous_turn(rig)
    snapshot = restored.attributes(header), restored.attributes(SERIES.counter)

    assert restored.process(intent) == OutboxEffectOutcome.APPLIED
    assert restored.process(intent) == OutboxEffectOutcome.ALREADY_DONE
    assert restored.attributes(intent)["state"] == IntentStatus.DONE
    assert len(restored.queue.messages()) == 1
    assert (restored.attributes(header), restored.attributes(SERIES.counter)) == snapshot
    assert restored.attributes(SERIES.grant(PREVIOUS, REVISION))["state"] == GrantState.PENDING


@pytest.mark.arch("§7.1 §7.4 P-05")
@pytest.mark.parametrize("field", ["issuerId", "fiscalEnvironment", "revision"])
def test_restored_turn_rechecks_the_superseding_header_at_commit(
    rig: SigningTestRig, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    restored, intent, header = _published_previous_turn(rig)
    before = restored.attributes(intent)
    transact = restored.state.transact

    def change_header(operations: tuple[StateOperation, ...]) -> None:
        transact((StatePatch(header, StateChanges(remove=frozenset({field})), ()),))
        transact(operations)

    monkeypatch.setattr(restored.state, "transact", change_header)
    assert restored.process(intent) == OutboxEffectOutcome.RETRY
    assert restored.attributes(intent) == before
