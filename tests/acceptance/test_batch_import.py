import json
from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock, patch

import pytest

from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.manifest_admission import manifest_reference
from invoicing.application.batches.batch_importer import AFTER_CHECKPOINT, BEFORE_CHECKPOINT
from invoicing.application.batches.batch_source import BatchSource
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.composition.batch_import import import_route
from invoicing.composition.intent_batch import consume
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.messaging.intent_message import IntentMessage
from invoicing.ports.messaging.message_visibility import MessageVisibility
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from tests.acceptance.test_batch_activation import _imports, _post
from tests.acceptance.test_batch_reservation import BATCH_BODY
from tests.acceptance.test_invoice_admission import SCOPE
from tests.fakes.import_rig import ImportRig
from tests.unit.test_manifest_admission import ManifestRig


@pytest.mark.arch("§4.1 §7.1")
def test_activated_batch_publishes_once_only_to_import_queue() -> None:
    rig = ImportRig()
    intent = rig.intent()
    assert rig.publisher.publish_pending(intent.key, SCOPE.environment)
    assert not rig.publisher.publish_pending(intent.key, SCOPE.environment)
    assert not rig.dispatch.messages()
    assert rig.queue.messages() == (
        IntentMessage(SCOPE.issuer_id, intent.message.intent_id, rig.batch_id),
    )


@pytest.mark.arch("§4.1 §7.1 §7.5")
@pytest.mark.parametrize("manifest", [False, True], ids=["inline", "manifest"])
def test_import_resumes_only_the_activated_version(manifest: bool) -> None:
    rig = ManifestRig()
    body = rig.body if manifest else BATCH_BODY
    batch_id = json.loads(_post(rig.service(), body=body).body)["id"]
    (stored,) = _imports(rig, batch_id)
    intent = OutboxIntent.read(stored, SCOPE.environment)
    assert intent is not None
    if manifest:
        reference = manifest_reference(rig.anchor())
        rig.objects.mark_deleted(reference.key)
        rig.objects.put_if_absent(reference.key, b"{}\n")
    source = BatchSource(rig.store, rig.objects)
    checkpoint = source.open(intent, SCOPE.target)
    assert checkpoint is not None
    assert checkpoint.position == 0 and checkpoint.count == 2
    assert [row.payload["externalId"] for row in source.entries(checkpoint)] == [
        "sale-test",
        "second",
    ]
    rig.store.transact((checkpoint.advance(1),))
    resumed = source.open(intent, SCOPE.target)
    assert resumed is not None and resumed.position == 1
    assert [row.payload["externalId"] for row in source.entries(resumed)] == ["second"]
    with pytest.raises(PreconditionFailed):
        rig.store.transact((checkpoint.advance(2),))
    assert source.open(intent, replace(SCOPE.target, issuer_id="other")) is None


@pytest.mark.arch("§7.1 §7.5 §8")
@pytest.mark.parametrize(("point", "position"), [(BEFORE_CHECKPOINT, 0), (AFTER_CHECKPOINT, 1)])
def test_batch_import_recovers_across_checkpoint_without_repeating_rows(
    point: FaultPoint, position: int
) -> None:
    rig = ImportRig(point)
    assert rig.publisher.publish_pending(rig.intent().key, SCOPE.environment)
    with pytest.raises(InjectedFault):
        rig.worker.process(
            rig.intent(), SCOPE.target, lambda: 120_000 if rig.positions else 180_000, rig.effects
        )
    assert rig.position() == position
    assert rig.positions == [1]
    assert rig.intent().state == IntentStatus.PUBLISHED
    rig.clock.advance(timedelta(minutes=1))
    assert rig.publisher.reconcile(rig.intent().key, SCOPE.environment)
    assert rig.queue.messages()[0] == rig.queue.messages()[1]
    assert (
        rig.worker.process(rig.intent(), SCOPE.target, lambda: 180_000, rig.effects)
        == OutboxEffectOutcome.APPLIED
    )
    assert rig.position() == 2 and rig.intent().state == IntentStatus.DONE
    assert (
        rig.worker.process(rig.intent(), SCOPE.target, lambda: 180_000, rig.effects)
        == OutboxEffectOutcome.ALREADY_DONE
    )
    assert rig.positions == [1, 2]


@pytest.mark.arch("§4.1 §7.1 §7.5")
def test_import_waits_for_publication_and_redrives_same_intent_at_margin() -> None:
    rig = ImportRig()
    pending = rig.intent()
    assert (
        rig.worker.process(pending, SCOPE.target, lambda: 180_000, rig.effects)
        == OutboxEffectOutcome.RETRY
    )
    assert not rig.positions
    assert rig.publisher.publish_pending(pending.key, SCOPE.environment)
    runtime = Mock(spec=Runtime, store=rig.store, environment=SCOPE.environment)
    route = import_route(
        rig.worker, SCOPE.environment, lambda: 120_000 if rig.positions else 180_000, rig.effects
    )
    body = json.dumps(
        {
            "issuerId": SCOPE.issuer_id,
            "resourceId": rig.batch_id,
            "intentId": pending.message.intent_id,
        }
    )
    event: JsonValue = {"Records": [{"messageId": "import", "body": body}]}
    assert consume(runtime, event, route, visibility=Mock(spec=MessageVisibility)) == {
        "batchItemFailures": []
    }
    assert rig.position() == 1
    assert rig.queue.messages() == (pending.message, pending.message)


@pytest.mark.arch("§7.1 §7.5")
def test_done_and_final_checkpoint_share_the_transaction() -> None:
    rig = ImportRig()
    assert rig.publisher.publish_pending(rig.intent().key, SCOPE.environment)
    with patch.object(rig.store, "transact", wraps=rig.store.transact) as transactions:
        outcome = rig.worker.process(rig.intent(), SCOPE.target, lambda: 180_000, rig.effects)
    assert outcome == OutboxEffectOutcome.APPLIED
    operations = transactions.call_args.args[0]
    writes = {operation.key: operation.changes.assign for operation in operations}
    assert writes[rig.intent().key]["state"] == IntentStatus.DONE
    assert writes[batch_header_key(rig.batch_id)]["importedThrough"] == 2


@pytest.mark.arch("§4.1 §7.1")
def test_import_rejects_wrong_environment_and_inactive_header() -> None:
    rig = ImportRig()
    assert rig.publisher.publish_pending(rig.intent().key, SCOPE.environment)
    other = replace(SCOPE.target, environment=FiscalEnvironment.PRODUCTION)
    assert (
        rig.worker.process(rig.intent(), other, lambda: 180_000, rig.effects)
        == OutboxEffectOutcome.IGNORED
    )
    pending = StateChanges(assign={"fiscalStatus": FiscalStatus.ADMISSION_PENDING})
    rig.store.transact((StatePatch(batch_header_key(rig.batch_id), pending),))
    with pytest.raises(ValueError, match="Inactive"):
        rig.worker.process(rig.intent(), SCOPE.target, lambda: 180_000, rig.effects)
    assert not rig.positions and rig.position() == 0
    assert rig.intent().state == IntentStatus.PUBLISHED


@pytest.mark.arch("§7.1 §7.5")
def test_resume_rejects_a_row_owned_by_another_document() -> None:
    rig = ImportRig(BEFORE_CHECKPOINT)
    assert rig.publisher.publish_pending(rig.intent().key, SCOPE.environment)
    with pytest.raises(InjectedFault):
        rig.worker.process(rig.intent(), SCOPE.target, lambda: 180_000, rig.effects)
    key = StateKey(batch_header_key(rig.batch_id).partition_key, "ITEM#00001")
    rig.store.transact((StatePatch(key, StateChanges(assign={"documentId": "different"})),))
    with pytest.raises(ValueError, match="another document"):
        rig.worker.process(rig.intent(), SCOPE.target, lambda: 180_000, rig.effects)
    assert rig.position() == 0 and rig.positions == [1, 2]


def _assert_inactive(rig: ImportRig) -> None:
    with pytest.raises(ValueError, match="Inactive"):
        rig.worker.process(rig.intent(), rig.scope.target, lambda: 180_000, rig.effects)
    assert not rig.positions and rig.position() == 0
    assert rig.store.get_strong(StateKey(f"BATCH#{rig.batch_id}", "ITEM#00001")) is None
    assert rig.intent().state == IntentStatus.PUBLISHED


@pytest.mark.arch("§1.1 §7.1")
def test_production_import_rejects_a_stale_activation_generation() -> None:
    scope = replace(SCOPE, environment=FiscalEnvironment.PRODUCTION)
    rig = ImportRig(scope=scope)
    assert rig.publisher.publish_pending(rig.intent().key, scope.environment)
    profile = StateKey(f"ISSUER#{scope.issuer_id}", f"PROFILE#{scope.environment}")
    generation = scope.activation_generation
    header = rig.store.get_strong(batch_header_key(rig.batch_id))
    assert header and header.attributes["activationGeneration"] == generation
    rig.store.transact(
        (StatePatch(profile, StateChanges(assign={"activationGeneration": generation + 1})),)
    )
    _assert_inactive(rig)


@pytest.mark.arch("§4.1 §7.1")
@pytest.mark.parametrize("mismatch", ["uncommitted", "revision"])
def test_import_rejects_uncommitted_or_mismatched_header(mismatch: str) -> None:
    rig = ImportRig()
    assert rig.publisher.publish_pending(rig.intent().key, SCOPE.environment)
    if mismatch == "uncommitted":
        decision = AdmissionDecision(DecisionOutcome.ABANDONED, rig.batch_id)
        with patch.object(AdmissionJournal, "decision", return_value=decision):
            _assert_inactive(rig)
        return
    key = batch_header_key(rig.batch_id)
    rig.store.transact((StatePatch(key, StateChanges(assign={"revision": 2})),))
    _assert_inactive(rig)
