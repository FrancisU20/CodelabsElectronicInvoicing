import json

import pytest

from invoicing.application.admission.admission_activator import AFTER_ACTIVATION, AdmissionActivator
from invoicing.application.admission.admission_error import NOT_CONFIRMED, NOT_FOUND, AdmissionError
from invoicing.application.admission.admission_records import admission_state_key, batch_header_key
from invoicing.application.admission.admission_service import (
    AFTER_ANCHOR,
    AFTER_COMMIT,
    AFTER_RESERVATION,
)
from invoicing.application.admission.admission_state import AdmissionState
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.manifest_admission import manifest_reference
from invoicing.application.batches.batch_queries import BatchQueries
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_range import StateRange
from tests.acceptance.test_batch_activation import DEADLINE
from tests.acceptance.test_invoice_admission import FEED_HEAD, SCOPE
from tests.acceptance.test_sign_invoice import SigningTestRig
from tests.fakes.batch_operations import import_intents, post_batch, reconcile_batch
from tests.fakes.bulk_dispatch import LAST, advance_bulk, import_batch
from tests.fakes.manifest_rig import ManifestRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.signing_identity import generate_identity as _generate_identity
from tests.fakes.soap_receiver import reception_sequence
from tests.integration.acceptance_stores import AcceptanceStores

pytestmark = [
    pytest.mark.arch("§4.1 §6.2 §7.1 §7.5 §17 P-02"),
    pytest.mark.parametrize("manifest", [False, True], ids=["inline", "manifest"]),
]


def _batch(manifest: bool) -> ManifestRig:
    batch = ManifestRig(LAST.encode())
    if not manifest:
        batch.body = json.dumps(
            {
                "batchExternalId": batch.request.external_id,
                "documentType": "01",
                "rows": [json.loads(LAST)],
            }
        )
    return batch


def _interrupt(batch: ManifestRig, point: FaultPoint) -> str:
    with pytest.raises(InjectedFault):
        post_batch(batch.service(point), body=batch.body)
    anchor = batch.journal.anchor(SCOPE.target, batch.request.admission_key)
    assert anchor
    return anchor.document_id


def _run_consumers(batch: ManifestRig, identifier: str, *, active: bool) -> None:
    rig = SigningTestRig(_generate_identity(), AcceptanceStores(batch.store, batch.objects))
    receiver = reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    intentions = import_intents(batch, identifier)
    assert len(intentions) == int(active)
    document = row_document_id(identifier, 1)
    if intentions:
        intent = OutboxIntent.read(intentions[0], SCOPE.environment)
        assert intent
        import_batch(batch, intent, rig)
        assert rig.series.attributes(intent.key)["state"] == IntentStatus.DONE
    if rig.series.intents(document):
        tuple(map(lambda stage: advance_bulk(rig, document), range(3)))
    partition = batch_header_key(identifier).partition_key
    rows = batch.store.query_strong(StateRange(partition, "ITEM#", "ITEM#~"), limit=2)
    assert len(rows.items) == int(active)
    assert (batch.store.get_strong(FEED_HEAD) is not None) == active
    assert rig.signer_spy.sign.call_count == receiver.receive.call_count == int(active)
    if active:
        assert rows.items[0].attributes["documentId"] == document


@pytest.mark.parametrize("point", [AFTER_ANCHOR, AFTER_RESERVATION, AFTER_COMMIT, AFTER_ACTIVATION])
def test_batch_cut_exposes_only_decided_work(manifest: bool, point: FaultPoint) -> None:
    batch = _batch(manifest)
    identifier = _interrupt(batch, point)
    decision = batch.journal.decision(SCOPE.target, batch.request.admission_key)
    queries = BatchQueries(batch.service(), batch.store, b"q" * 32)
    if point in (AFTER_ANCHOR, AFTER_RESERVATION):
        assert decision is None
        with pytest.raises(AdmissionError) as failure:
            queries.read(SCOPE, identifier, None)
        assert failure.value.code in (NOT_FOUND, NOT_CONFIRMED)
        _run_consumers(batch, identifier, active=False)
        return
    assert decision and decision.outcome == DecisionOutcome.COMMITTED
    assert len(import_intents(batch, identifier)) == int(point == AFTER_ACTIVATION)
    assert queries.read(SCOPE, identifier, None)["id"] == identifier
    _run_consumers(batch, identifier, active=True)


@pytest.mark.parametrize("recovery", ["get", "activator", "reconciler"])
def test_batch_lost_response_activates_once(manifest: bool, recovery: str) -> None:
    batch = _batch(manifest)
    identifier = _interrupt(batch, AFTER_COMMIT)
    activator = AdmissionActivator(
        AdmissionState(batch.store, batch.observer), batch.journal, MemoryFaultInjector()
    )
    key = admission_state_key(batch.request.admission_key)
    batch.clock.advance(DEADLINE)
    queries = BatchQueries(batch.service(), batch.store, b"q" * 32)
    if recovery == "activator":
        assert activator.activate(key, SCOPE.environment)
    if recovery == "reconciler":
        assert reconcile_batch(batch)
    assert queries.read(SCOPE, identifier, None)["id"] == identifier
    assert not activator.activate(key, SCOPE.environment)
    assert not reconcile_batch(batch)
    replay = post_batch(batch.service(), body=batch.body)
    assert replay.status_code == 202 and json.loads(replay.body)["id"] == identifier
    _run_consumers(batch, identifier, active=True)


def test_batch_competing_transports_materialize_only_the_winner(manifest: bool) -> None:
    batch = _batch(manifest)
    loser = _interrupt(batch, AFTER_ANCHOR)
    with pytest.raises(InjectedFault):
        post_batch(batch.service(AFTER_RESERVATION), "winner", batch.body)
    pending = post_batch(batch.service(), body=batch.body)
    assert (
        pending.status_code == 409 and json.loads(pending.body)["code"] == "ADMISSION_IN_PROGRESS"
    )
    winner = post_batch(batch.service(), "winner", batch.body)
    replay = post_batch(batch.service(), body=batch.body)
    identifier = json.loads(winner.body)["id"]
    assert winner.status_code == replay.status_code == 202
    assert loser != identifier == json.loads(replay.body)["id"]
    assert not import_intents(batch, loser)
    assert not batch.store.query_strong(
        StateRange(f"BATCH#{loser}", "ITEM#", "ITEM#~"), limit=1
    ).items
    if manifest:
        batch.objects.expire(batch.source.key)
        owner = batch.store.get_strong(batch.request.reservation_key)
        assert owner
        payload = batch.journal.payload(
            SCOPE.target, str(owner.attributes["ownerAdmissionKey"]), identifier
        )
        assert batch.objects.size(manifest_reference(payload)) == len(LAST.encode())
    _run_consumers(batch, identifier, active=True)
