import json
from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock, patch

import pytest

from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.batches.batch_lifecycle import BatchLifecycle
from invoicing.application.delivery.delivery_journal import DeliveryJournal
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_source import DeliverySource
from invoicing.application.delivery.email_event import EmailEvent
from invoicing.application.delivery.email_ingress import EmailIngress
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.ride_archive import RideArchive
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.application.document_effects import enqueue_turn
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.templates.template_catalog import TemplateCatalog
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_batch_rows import materialize
from tests.acceptance.test_delivery_guards import HEADER, PROGRESS, GuardRig
from tests.acceptance.test_delivery_safety import ENVIRONMENT, RECIPIENT
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_series_turn import CUT, SERIES
from tests.acceptance.test_sign_invoice import SigningTestRig
from tests.fakes.authorized_document import authorize_received
from tests.fakes.batch_operations import import_intents, post_batch
from tests.fakes.bulk_dispatch import FIRST, LAST, advance_bulk, import_batch
from tests.fakes.delivery_setup import fiscal_artifacts, source, worker
from tests.fakes.import_rig import ImportRig
from tests.fakes.mail_controls import cipher, control
from tests.fakes.manifest_rig import ManifestRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.signing_identity import generate_identity
from tests.fakes.soap_receiver import reception_sequence
from tests.integration.acceptance_stores import AcceptanceStores

pytestmark = pytest.mark.arch("§7.1 §7.5 §13.1 §13.2")
ROWS = [{**json.loads(FIRST), "deliveryEmail": RECIPIENT}, json.loads(LAST)]


def _admit(objects: Mock, manifest: bool) -> tuple[ManifestRig, OutboxIntent]:
    batch = ManifestRig(b"\n".join(json.dumps(row).encode() for row in ROWS), objects=objects)
    envelope = json.loads(batch.body)
    body = batch.body
    if not manifest:
        objects.reset_mock()
        body = json.dumps(
            {"documentType": "01", "batchExternalId": envelope["batchExternalId"], "rows": ROWS}
        )
    accepted = post_batch(batch.service(), body=body)
    assert accepted.status_code == 202
    (stored,) = import_intents(batch, json.loads(accepted.body)["id"])
    intent = OutboxIntent.read(stored, SCOPE.environment)
    assert intent
    return batch, intent


def _record_notice(batch: ManifestRig, journal: DeliveryJournal, notice: DeliveryNotice) -> None:
    now = batch.clock.now()
    assert journal.attempted(notice, EmailProvider.SIMULATOR, now)
    journal.result(notice, DeliveryStatus.SENT, notice.attempt_id)
    ingress = EmailIngress(
        SCOPE.environment,
        control(),
        batch.objects,
        SuppressionStore(batch.store, cipher()),
        MemoryFaultInjector(),
        clock=batch.clock,
    )
    ingress.receive(
        EmailEvent(
            SCOPE.environment,
            SCOPE.issuer_id,
            notice.attempt_id,
            notice.attempt_id,
            RECIPIENT,
            DeliveryStatus.DELIVERED,
            now,
        )
    )


def _delivery(batch: ManifestRig, document: str, catalogs: int) -> None:
    renderer = InvoiceRide()
    archive = RideArchive(
        batch.objects, renderer, Mock(return_value=renderer) if catalogs else None
    )
    catalog = TemplateCatalog(batch.store) if catalogs else None
    source = DeliverySource(batch.store, batch.objects, batch.journal, archive, catalog)
    progress = DocumentProgress(SCOPE.target, document, 1)
    notice = source.load(progress, "initial-rev1", document.replace("-", "")[:26], authorized=True)
    assert notice and notice.recipient == RECIPIENT
    journal = DeliveryJournal(batch.objects, cipher())
    journal.request(notice)
    if catalogs == 2:
        journal.pin_email(notice, lambda: None, Mock())
    _record_notice(batch, journal, notice)
    followup = replace(notice, retry_attempt_id=notice.intent_id[1:] + "X")
    _record_notice(batch, journal, followup)
    assert source.load(progress, notice.request_id, notice.intent_id, authorized=True) == notice
    assert journal.restore(progress, notice.request_id)
    if catalogs == 2:
        assert journal.pin_email(notice, Mock(side_effect=AssertionError), Mock()) is None


def _complete(batch: ManifestRig, intent: OutboxIntent, catalogs: int) -> None:
    rig = SigningTestRig(generate_identity(), AcceptanceStores(batch.store, batch.objects))
    rig.series.initializer.execute(replace(SERIES, establishment="002"), CUT)
    import_batch(batch, intent, rig)

    def authorize(position: int) -> None:
        document = row_document_id(intent.message.resource_id, position)
        reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
        tuple(map(lambda stage: advance_bulk(rig, document), range(3)))
        authorize_received(rig, document, 1)
        _delivery(batch, document, catalogs)
        rig.series.clock.advance(timedelta(seconds=1))

    tuple(map(authorize, (1, 2)))
    batch.clock.advance(timedelta(minutes=5))
    lifecycle = BatchLifecycle(batch.store, batch.objects, batch.clock)
    key = batch_header_key(intent.message.resource_id)
    assert lifecycle.reconcile(key, SCOPE.environment)
    assert "closedAt" in rig.series.attributes(key)


@pytest.mark.parametrize("manifest", [False, True], ids=["inline", "manifest"])
@pytest.mark.parametrize(
    ("catalogs", "per_row"), [(0, 13), (1, 14), (2, 15)], ids=["base", "ride", "both"]
)
def test_batch_origin_writes_match_catalog_budget(
    manifest: bool, catalogs: int, per_row: int
) -> None:
    objects = Mock(wraps=MemoryObjectStore())
    batch, intent = _admit(objects, manifest)
    _complete(batch, intent, catalogs)
    keys = [call.args[0] for call in objects.put_if_absent.call_args_list]
    assert len(keys) == len(set(keys))
    assert sum(key.endswith(".template.json") for key in keys) == len(ROWS) * (catalogs >= 1)
    assert sum(key.endswith("email-template.json") for key in keys) == len(ROWS) * (catalogs == 2)
    assert objects.copy_manifest.call_count == int(manifest)
    assert objects.set_tags.call_count == 1
    assert objects.set_tags.call_args.args[0].key.endswith("/anchor.json")
    protected = [call.args[0].key for call in objects.extend_retention.call_args_list]
    assert sum(key.startswith("manifests/") for key in protected) == 2 * int(manifest)
    assert sorted(key.split("/")[-1] for key in protected if key.startswith("admissions/")) == [
        "anchor.json",
        "decision.json",
    ]
    assert len(keys) + objects.copy_manifest.call_count == per_row * len(ROWS) + 2 + 2 * int(
        manifest
    )


def test_open_batch_review_writes_only_the_due_header_every_five_minutes() -> None:
    rig = ImportRig()
    materialize(rig)
    key = batch_header_key(rig.batch_id)
    lifecycle = BatchLifecycle(rig.store, rig.objects, rig.clock)
    with patch.object(rig.store, "transact", wraps=rig.store.transact) as writes:
        rig.clock.advance(timedelta(minutes=4))
        assert not lifecycle.reconcile(key, SCOPE.environment)
        writes.assert_not_called()
        rig.clock.advance(timedelta(minutes=1))
        assert lifecycle.reconcile(key, SCOPE.environment)
        writes.assert_called_once()
        (update,) = writes.call_args.args[0]
        assert update.key == key and set(update.changes.assign) == {"dueAt"}


@pytest.mark.parametrize("authorized_first", [True, False])
def test_batch_delivery_budget_tracks_actual_notice_variants(authorized_first: bool) -> None:
    rig = GuardRig()
    fiscal_artifacts(rig)
    header = rig.state.get_strong(HEADER)
    assert header
    if not authorized_first:
        rig.fiscal_header()
    delivery_worker = worker(rig, source(rig))

    def deliver(operation: DeliveryOperation) -> None:
        pending = enqueue_turn(PROGRESS, rig.clock.now(), operation=operation).state_item
        published = replace(
            pending, attributes={**pending.attributes, "state": IntentStatus.PUBLISHED}
        )
        rig.state.transact((StatePut(published),))
        assert (
            delivery_worker.process(pending.key, ENVIRONMENT, PROGRESS.revision, operation)
            is OutboxEffectOutcome.APPLIED
        )

    deliver(DeliveryOperation.INITIAL)
    if not authorized_first:
        rig.state.transact((StatePut(header),))
    deliver(DeliveryOperation.AUTHORIZED)
    expected = 1 if authorized_first else 2
    assert rig.sender.send.call_count == expected
    entries = rig.objects.list_prefix("deliveries/", limit=30).objects
    assert sum(entry.key.endswith("/request.json") for entry in entries) == expected
    assert len(rig.objects.list_prefix("delivered/", limit=20).objects) == expected
    assert sum(entry.key.endswith(".attempt.json") for entry in entries) == expected
    assert sum(entry.key.endswith(".result.json") for entry in entries) == expected
    assert not any(entry.key.endswith("email-template.json") for entry in entries)
    assert not rig.objects.list_prefix("email-events/", limit=10).objects
