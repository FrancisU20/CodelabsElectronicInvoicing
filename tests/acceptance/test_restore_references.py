from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from json import loads

import pytest

from invoicing.adapters.sri_soap.authorization_classifier import AuthorizationClassifier
from invoicing.application.admission.admission_error import AdmissionError
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.document_actions.cancellation_rules import CANCELLATION_RESULT_CONFLICT
from invoicing.application.document_actions.cancellation_state import (
    CANCELLATION_STATE,
    CancellationState,
)
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.restore.admission_discovery import AdmissionDiscovery
from invoicing.application.restore.erp_entry import ErpEntry
from invoicing.application.restore.erp_series import ErpSeries
from invoicing.application.restore.plan_line import PlanLine
from invoicing.application.restore.restore_admissions import RestoreAdmissions
from invoicing.application.restore.restore_orchestrator import RestoreOrchestrator
from invoicing.application.restore.restore_series import RestoreSeries
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.application.restore.series_evidence import SeriesEvidence
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.m2m_route import CANCELLATIONS, REDELIVERIES
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_batch_replay import _content
from tests.acceptance.test_document_actions import (
    CANCEL,
    REDELIVER,
    _authorized_note,
    _invoice,
    _post,
)
from tests.acceptance.test_granted_series_turn import PREVIOUS, REVISION
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_invoice_correction import _correct, _returned
from tests.acceptance.test_restore_admissions import PROFILE
from tests.acceptance.test_restore_orchestrator import APPROVAL, CONTROL, PROOF, RUN
from tests.acceptance.test_series_turn import CUT, SERIES
from tests.acceptance.test_sign_invoice import SigningTestRig
from tests.acceptance.test_soap_dispatch import rig as rig
from tests.fakes.authorized_document import authorizer, soap
from tests.fakes.batch_operations import post_batch
from tests.fakes.batch_rig import TRANSPORT
from tests.fakes.manifest_rig import ManifestRig
from tests.fakes.memory_control_params import MemoryControlParams
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore

pytestmark = pytest.mark.arch("§6.2 §7.4 §17 P-09")


def _recover(
    batch: ManifestRig,
    snapshot: tuple[StateItem, ...],
    *,
    origin: RestoreSeries | None = None,
    entry: ErpEntry | None = None,
) -> RestoreOrchestrator:
    _rewind(batch.store, snapshot)
    run = replace(RUN, point=batch.clock.now() - timedelta(days=30, seconds=1))
    proof = replace(PROOF, paused_at=batch.clock.now())
    batch.clock.advance(timedelta(seconds=15))
    restore = RestoreOrchestrator(run, batch.objects, MemoryControlParams(CONTROL), batch.clock)
    restore.freeze(proof, APPROVAL)
    restore.execute(RestoreStep.TABLE, lambda: 1)
    restore.execute(RestoreStep.VALIDATE, lambda: 1, approval_digest=APPROVAL)
    discovery = AdmissionDiscovery(batch.objects, run)
    assert discovery.discover(restore) >= 1
    recovery = RestoreAdmissions(batch.store, batch.objects, batch.observer)
    discovery.apply(restore, recovery)
    discovery.verify_owners(restore, recovery.verify_owner)
    _references(
        batch,
        discovery,
        restore,
        recovery.restore_reference
        if not origin or not entry
        else lambda target, line: recovery.restore_reference(
            target, line, prior=lambda prior: origin.recover_predecessor(entry, prior)
        ),
    )
    return restore


def _rewind(store: MemoryStateStore, snapshot: tuple[StateItem, ...]) -> None:
    previous = {record.key for record in snapshot}
    deleted = tuple(
        StateDelete(record.key) for record in store.snapshot() if record.key not in previous
    )
    store.transact((*deleted, *map(StatePut, snapshot)))


def _references(
    batch: ManifestRig,
    discovery: AdmissionDiscovery,
    restore: RestoreOrchestrator,
    apply: Callable[[AdmissionTarget, PlanLine], None],
) -> None:
    def repeat(target: AdmissionTarget, line: PlanLine) -> None:
        apply(target, line)
        projected = batch.store.snapshot()
        apply(target, line)
        assert batch.store.snapshot() == projected

    discovery.restore_references(restore, repeat)


def _verify_replay(batch: ManifestRig, post: Callable[[str], HttpResponse]) -> None:
    before = batch.store.snapshot()
    original = post(TRANSPORT)
    assert original.status_code == 202
    references = tuple(
        record
        for record in batch.store.snapshot()
        if record.key.sort_key.startswith(("CANCELREF#", "DELIVREF#", "CORRREF#", "BATCHREF#"))
    )
    assert len(references) == 1

    def verify() -> None:
        current = batch.store.snapshot()
        assert batch.store.get_strong(references[0].key) == references[0]

        def replay(transport: str) -> None:
            answer = post(transport)
            assert answer.status_code == 202 and answer.headers["Idempotent-Replay"] == "true"
            assert answer.headers.get("Location") == original.headers.get("Location")
            assert loads(original.body).items() <= loads(answer.body).items()

        replay(TRANSPORT)
        replay("fresh")
        assert current == batch.store.snapshot()

    batch.clock.advance(timedelta(days=30))
    verify()
    _recover(batch, before)
    verify()


@pytest.mark.parametrize("route", ["correction", CANCELLATIONS, REDELIVERIES])
def test_document_references_replay_at_day_thirty_and_after_restore(
    rig: SigningTestRig, route: str
) -> None:
    document = _returned(rig) if route == "correction" else _invoice(rig)
    assert isinstance(rig.series.objects, MemoryObjectStore)
    assert isinstance(rig.series.state, MemoryStateStore)
    batch = ManifestRig(objects=rig.series.objects)
    batch.store = rig.series.state
    batch.clock = rig.series.clock

    def submit(transport: str) -> HttpResponse:
        if route == "correction":
            return _correct(rig, document, transport)
        return _post(
            rig,
            document,
            route,
            CANCEL if route == CANCELLATIONS else REDELIVER,
            transport=transport,
        )

    sequential = rig.series.attributes(document_header_key(document))["sequential"]
    count = len(rig.series.intents(document))
    _verify_replay(batch, submit)
    assert rig.series.attributes(document_header_key(document))["sequential"] == sequential
    assert len(rig.series.intents(document)) == count + int(route != CANCELLATIONS)
    if route == "correction":
        rejected = _correct(rig, document, "other", {"razonSocialComprador": "DIFFERENT"})
        assert (
            rejected.status_code == 409 and loads(rejected.body)["code"] == "BUSINESS_KEY_CONFLICT"
        )


def _cancellation_batch(rig: SigningTestRig) -> ManifestRig:
    assert isinstance(rig.series.objects, MemoryObjectStore)
    assert isinstance(rig.series.state, MemoryStateStore)
    batch = ManifestRig(objects=rig.series.objects)
    batch.store = rig.series.state
    batch.clock = rig.series.clock
    return batch


def _request_cancellation(rig: SigningTestRig, document: str, missing_request: bool) -> None:
    objects = rig.series.objects
    assert isinstance(objects, MemoryObjectStore)
    existing = set(objects.created)
    assert _post(rig, document, CANCELLATIONS, CANCEL, transport="requested-0").status_code == 202
    if missing_request:
        (decision,) = (
            ref.key
            for ref in objects.created.keys() - existing
            if ref.key.endswith("/decision.json")
        )
        objects.mark_deleted(decision)


@pytest.mark.parametrize(
    ("skew", "missing_request"),
    [(0, False), (-1, False), (0, True)],
    ids=["same-time", "earlier-result", "orphan-result"],
)
def test_restore_cancellation_result_requires_its_request(
    rig: SigningTestRig, skew: int, missing_request: bool
) -> None:
    document = _invoice(rig)
    batch = _cancellation_batch(rig)
    before = batch.store.snapshot()
    _request_cancellation(rig, document, missing_request)
    batch.clock.advance(timedelta(seconds=skew))
    confirmed = {**CANCEL, "outcome": CancellationState.CONFIRMED, "evidenceRef": "portal-0001"}
    assert _post(rig, document, CANCELLATIONS, confirmed, transport="result-0").status_code == 202
    batch.clock.advance(timedelta(days=30))
    if missing_request:
        with pytest.raises(AdmissionError, match=CANCELLATION_RESULT_CONFLICT):
            _recover(batch, before)
        return
    _recover(batch, before)
    assert (
        rig.series.attributes(document_header_key(document))[CANCELLATION_STATE]
        == CancellationState.CONFIRMED
    )
    replay = _post(rig, document, CANCELLATIONS, confirmed, transport="fresh")
    assert replay.status_code == 202 and replay.headers["Idempotent-Replay"] == "true"
    changed = {**confirmed, "evidenceRef": "portal-0002"}
    rejected = _post(rig, document, CANCELLATIONS, changed, transport="changed")
    assert rejected.status_code == 409 and loads(rejected.body)["code"] == "BUSINESS_KEY_CONFLICT"


@pytest.mark.parametrize(("result_offset", "invoice_delay"), [(-1, 3), (0, 0)])
def test_restore_note_cancellation_releases_balance_before_invoice_cancellation(
    rig: SigningTestRig,
    result_offset: int,
    invoice_delay: int,
) -> None:
    invoice = _invoice(rig)
    note = _authorized_note(rig, invoice)
    batch = _cancellation_batch(rig)
    before = batch.store.snapshot()
    _request_cancellation(rig, note, missing_request=False)
    batch.clock.advance(timedelta(seconds=result_offset))
    confirmed = {**CANCEL, "outcome": CancellationState.CONFIRMED, "evidenceRef": "portal-0001"}
    assert _post(rig, note, CANCELLATIONS, confirmed, transport="result-0").status_code == 202
    batch.clock.advance(timedelta(seconds=invoice_delay))
    assert _post(rig, invoice, CANCELLATIONS, CANCEL, transport="cancel-invoice").status_code == 202
    batch.clock.advance(timedelta(days=30))
    _recover(batch, before)
    assert (
        rig.series.attributes(document_header_key(invoice))[CANCELLATION_STATE]
        == CancellationState.REQUESTED
    )


@pytest.mark.parametrize("manifest", [False, True], ids=["inline", "manifest"])
def test_batch_references_replay_at_day_thirty_and_after_restore(manifest: bool) -> None:
    batch = ManifestRig()
    batch.store.transact((StatePut(PROFILE),))

    def submit(transport: str) -> HttpResponse:
        return post_batch(batch.service(), transport, _content(batch, manifest, changed=False))

    _verify_replay(batch, submit)
    rejected = post_batch(batch.service(), "other", _content(batch, manifest, changed=True))
    assert rejected.status_code == 409 and loads(rejected.body)["code"] == "BUSINESS_KEY_CONFLICT"
    assert sum(record.key.sort_key.startswith("INTENT#") for record in batch.store.snapshot()) == 1


def test_correction_restores_from_before_the_original_admission(rig: SigningTestRig) -> None:
    assert isinstance(rig.series.objects, MemoryObjectStore)
    assert isinstance(rig.series.state, MemoryStateStore)
    batch = ManifestRig(objects=rig.series.objects)
    batch.store = rig.series.state
    batch.clock = rig.series.clock
    rig.patch_profile(StateChanges(assign={"correctionEnabled": True}))
    cut = batch.store.snapshot()
    identifier = _returned(rig)
    assert _correct(rig, identifier, TRANSPORT).status_code == 202
    entry = ErpEntry(
        DocumentProgress(SCOPE.target, identifier, REVISION), rig.access_key(identifier), 1
    )
    ledger = ErpSeries(SERIES, replace(CUT, sequential=PREVIOUS), (entry,))
    recovery = RestoreSeries(
        batch.store,
        SeriesEvidence(
            batch.objects, rig.xml, authorizer(soap(entry.access_key)), AuthorizationClassifier()
        ),
    )
    batch.clock.advance(timedelta(days=30))
    restore = _recover(batch, cut, origin=recovery, entry=entry)
    assert recovery.apply(restore, (ledger,)) == 1
    assert rig.access_key(identifier) == entry.access_key
    before = batch.store.snapshot()
    answer = _correct(rig, identifier, "another")
    assert answer.status_code == 202 and answer.headers["Idempotent-Replay"] == "true"
    assert before == batch.store.snapshot()
