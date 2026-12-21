import json
from dataclasses import replace
from datetime import timedelta

import pytest

from invoicing.adapters.sri_soap.authorization_classifier import AuthorizationClassifier
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.restore.erp_entry import ErpEntry
from invoicing.application.restore.erp_series import ErpSeries
from invoicing.application.restore.restore_series import RestoreSeries
from invoicing.application.restore.series_evidence import SeriesEvidence
from invoicing.application.series.numbering_mode import NumberingMode
from invoicing.application.series.series_cut import SeriesCut
from invoicing.application.series.series_error import SeriesError
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.series.series_identity import MAX_SEQUENTIAL
from invoicing.domain.access_key import AccessKey
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_invoice_admission import BODY, SCOPE
from tests.acceptance.test_restore_orchestrator import RUN
from tests.acceptance.test_series_turn import CUT, SERIES, SeriesTestRig
from tests.acceptance.test_sign_invoice import SigningTestRig
from tests.fakes.authorized_document import authorize_received, authorizer, signed_xml, soap
from tests.fakes.authorized_document import entry as authorization_entry
from tests.fakes.batch_operations import import_intents, post_batch
from tests.fakes.bulk_dispatch import LAST, advance_bulk, import_batch
from tests.fakes.manifest_rig import ManifestRig
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.signing_identity import generate_identity
from tests.fakes.soap_receiver import reception_sequence
from tests.integration.acceptance_stores import AcceptanceStores

pytestmark = pytest.mark.arch("§7.2")
AUTOMATIC_BODY = BODY.replace('"secuencial":"000001042",', "")


@pytest.fixture
def automatic() -> SeriesTestRig:
    rig = SeriesTestRig()
    rig.clock.advance(timedelta(hours=12))
    rig.initializer.execute(SERIES, CUT, mode=NumberingMode.AUTOMATIC)
    return rig


def _submit(rig: SeriesTestRig, sale: str) -> str:
    receipt = rig.invoice.post(SCOPE, f"request-{sale}", AUTOMATIC_BODY.replace("sale-test", sale))
    assert receipt.status_code == 202, receipt.body
    return receipt.headers["Location"].rsplit("/", 1)[-1]


def test_initialize_existing_series_cannot_switch_modes(automatic: SeriesTestRig) -> None:
    with pytest.raises(SeriesError):
        automatic.initializer.execute(SERIES, CUT)
    assert not automatic.initializer.execute(SERIES, CUT, mode=NumberingMode.AUTOMATIC)


def test_admission_rejects_mixed_numbering_before_assignment(automatic: SeriesTestRig) -> None:
    external = SeriesTestRig()
    external.initializer.execute(SERIES, CUT)
    assert external.invoice.post(SCOPE, "external-request", AUTOMATIC_BODY).status_code == 400
    assert automatic.invoice.post(SCOPE, "automatic-request", BODY).status_code == 400
    assert automatic.state.get_strong(SERIES.number(1042)) is None


def test_automatic_competing_transactions_only_one_reserves_cursor(
    automatic: SeriesTestRig,
) -> None:
    first = _submit(automatic, "first-sale")
    second = _submit(automatic, "second-sale")

    def reserve(document: str) -> None:
        automatic.state.transact(effects[document].operations)

    effects = {
        document: automatic.turns.prepare(
            automatic.turns.load(DocumentProgress(SCOPE.target, document, 1))
        )
        for document in (first, second)
    }
    reserve(second)
    with pytest.raises(PreconditionFailed):
        reserve(first)
    assert automatic.attributes(SERIES.number(1042))["documentId"] == second
    assert "sequential" not in automatic.attributes(document_header_key(first))


def test_automatic_claim_after_crash_keeps_key_and_hides_reservation(
    automatic: SeriesTestRig,
) -> None:
    document = _submit(automatic, "repeat-sale")
    assert automatic.start(document) == OutboxEffectOutcome.APPLIED
    assert _submit(automatic, "repeat-sale") == document
    assert "secuencial" not in json.loads(automatic.invoice.get(SCOPE, document).body)
    (intent,) = (
        key
        for key in automatic.intents(document)
        if automatic.attributes(key)["state"] == IntentStatus.PENDING
    )
    assert automatic.outbox.publish_pending(intent, SCOPE.environment)
    automatic.arm_write_conflicts(1)
    assert automatic.process(intent) == OutboxEffectOutcome.RETRY
    claim = automatic.claims.read(SERIES.claim(1042))
    assert claim and claim["documentId"] == document
    assert automatic.process(intent) == OutboxEffectOutcome.APPLIED
    assert json.loads(automatic.invoice.get(SCOPE, document).body)["secuencial"] == "000001042"
    key = AccessKey.decode(str(automatic.attributes(document_header_key(document))["accessKey"]))
    assert key.numeric_code == claim["numericCode"]


AUTOMATIC_SERIES = replace(SERIES, point="996")


def _automatic_batch(cut: SeriesCut = CUT) -> tuple[SigningTestRig, str, MemoryStateStore]:
    row = json.loads(LAST)
    del row["secuencial"]
    row["ptoEmi"] = AUTOMATIC_SERIES.point
    batch = ManifestRig(json.dumps(row).encode())
    batch.clock.advance(timedelta(hours=12))
    rig = SigningTestRig(generate_identity(), AcceptanceStores(batch.store, batch.objects))
    rig.series.clock.advance(timedelta(hours=12))
    rig.series.initializer.execute(AUTOMATIC_SERIES, cut, mode=NumberingMode.AUTOMATIC)
    reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    receipt = post_batch(batch.service(), body=batch.body)
    assert receipt.status_code == 202, receipt.body
    identifier = json.loads(receipt.body)["id"]
    intent = OutboxIntent.read(import_intents(batch, identifier)[0], SCOPE.environment)
    assert intent
    import_batch(batch, intent, rig)
    destination = MemoryStateStore()
    destination.transact(tuple(map(StatePut, batch.store.snapshot())))
    return rig, row_document_id(identifier, 1), destination


def test_restore_before_automatic_assignment_rebuilds_signed_batch_number() -> None:
    rig, document, destination = _automatic_batch()
    tuple(map(lambda stage: advance_bulk(rig, document), range(4)))
    authorize_received(rig, document, 1)
    access = rig.access_key(document)
    assert AccessKey.decode(access).sequential == "000001042"
    entry = ErpEntry(DocumentProgress(SCOPE.target, document, 1), access, 1)
    evidence = SeriesEvidence(
        rig.series.objects,
        rig.xml,
        authorizer(soap(access, authorization_entry(signed_xml(rig, document)))),
        AuthorizationClassifier(),
    )
    ledger = ErpSeries(AUTOMATIC_SERIES, replace(CUT, sequential=1042), (entry,))
    recovery = RestoreSeries(destination, evidence)
    assert recovery.reconcile(RUN, ledger) == 1
    restored = destination.get_strong(document_header_key(document))
    assert restored and restored.attributes["accessKey"] == access
    index = destination.get_strong(AUTOMATIC_SERIES.number(1042))
    assert index and index.attributes["documentId"] == document


def test_external_admission_before_initialization_prevents_automatic_takeover() -> None:
    rig = SeriesTestRig()
    document = rig.admit(1042)
    with pytest.raises(SeriesError):
        rig.initializer.execute(SERIES, CUT, mode=NumberingMode.AUTOMATIC)
    assert rig.initializer.execute(SERIES, CUT)
    assert rig.start(document) == OutboxEffectOutcome.APPLIED


def test_exhausted_automatic_batch_row_is_terminal() -> None:
    rig, document, snapshot = _automatic_batch(replace(CUT, sequential=MAX_SEQUENTIAL))
    assert not rig.series.intents(document)
    assert any(
        row.attributes.get("errorCode") == SeriesErrorCode.EXHAUSTED for row in snapshot.snapshot()
    )
