import json
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta

import pytest

from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import INITIAL_REVISION, document_header_key
from invoicing.application.dispatch.attempt_journal import AttemptJournal
from invoicing.application.dispatch.dispatch_completion import DispatchCompletion
from invoicing.application.dispatch.dispatch_invoice import DispatchInvoice
from invoicing.application.dispatch.dispatch_settings import CERTIFICATION_LIMITS, DispatchSettings
from invoicing.application.dispatch.soap_limiter import SoapLimiter
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.application.series.gap_resolution import GapResolution
from invoicing.application.series.initialize_series import InitializeSeries
from invoicing.application.series.release_series_turn import ReleaseSeriesTurn
from invoicing.application.series.resolve_series_gap import ResolveSeriesGap
from invoicing.application.series.series_claims import VOIDED, SeriesClaims
from invoicing.application.series.series_cut import SeriesCut
from invoicing.application.series.series_error import SeriesError
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.application.series.series_turn_worker import SeriesTurnWorker
from invoicing.application.series.series_turns import (
    CLIENT_BLOCK_RETRY,
    ORDER_HOLD_MAX,
    SERIES_GAP_STILL_OPEN_METRIC,
    SERIES_NOT_INITIALIZED_METRIC,
    SeriesTurns,
)
from invoicing.application.series.turn_receipt import TurnReceipt
from invoicing.application.signing.sign_invoice import SignInvoice
from invoicing.application.signing.signed_invoice_archive import SignedInvoiceArchive
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.handlers.gap_resolution_handler import GapResolutionHandler
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_receiver import SriReceiver
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_value import StateValue
from tests.acceptance.test_invoice_admission import BODY, SCOPE, _client
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_queue import MemoryQueue
from tests.fakes.memory_sri_client import MemorySriClient
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.memory_xml_signer import MemoryXmlSigner
from tests.fakes.recording_transition_observer import RecordingTransitionObserver
from tests.integration.acceptance_stores import AcceptanceStores

SERIES = SeriesIdentity(SCOPE.environment, SCOPE.issuer_ruc, "001", "001", "01")
CUT = SeriesCut(1041, date(2026, 12, 10), "erp-export-fixture")
GAP_PATH = "/v1/issuers/issuer-test/series/001-001-01/gap-resolutions"
FEED_EVENTS = StateRange("FEED#CERTIFICATION#issuer-test", "SEQ#", "SEQ#~")
START = datetime(2026, 12, 10, tzinfo=UTC)


class SeriesTestRig:
    def __init__(self, stores: AcceptanceStores | None = None) -> None:
        selected = stores or AcceptanceStores(MemoryStateStore(), MemoryObjectStore())
        self.state = selected.state
        self.state.transact(
            (StatePut(StateItem(StateKey(f"CLIENT#{SCOPE.client_id}", "PROFILE"), {})),)
        )
        self.objects = selected.objects
        self.clock = MemoryClock(START)
        self.observer = RecordingTransitionObserver()
        self.queue = MemoryQueue()
        self.initializer = InitializeSeries(self.state)
        self.release = ReleaseSeriesTurn(self.state, self.clock, self.observer)
        self.claims = SeriesClaims(self.objects)
        self.turns = SeriesTurns(self.state, self.claims, self.clock, self.observer)
        self.outbox = OutboxPublisher(
            self.state,
            self.queue,
            self.clock,
            OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
            observer=self.observer,
        )
        invoice_xml = SriInvoiceXml()
        signing = SignInvoice(
            self.state,
            AdmissionJournal(self.objects),
            invoice_xml,
            MemoryXmlSigner(()),
            archive=SignedInvoiceArchive(self.objects, invoice_xml),
            clock=self.clock,
            observer=self.observer,
            faults=MemoryFaultInjector(),
        )
        self.dispatch = self.make_dispatch(MemorySriClient(SCOPE.environment))
        self.worker = SeriesTurnWorker(self.turns, self.outbox, signing, self.dispatch)
        self.invoice = _client(self.objects, self.state, MemoryFaultInjector(), self.clock)
        self.gaps = GapResolutionHandler(
            ResolveSeriesGap(self.state, self.claims, self.clock, self.observer)
        )

    def arm_write_conflicts(self, count: int) -> None:
        assert isinstance(self.state, MemoryStateStore)
        self.state.arm_write_conflicts(count)

    def make_dispatch(
        self,
        receiver: SriReceiver,
        faults: MemoryFaultInjector | None = None,
        limits: DispatchSettings = CERTIFICATION_LIMITS,
    ) -> DispatchInvoice:
        journal = AttemptJournal(self.objects)
        limiter = SoapLimiter(self.state, self.clock, limits, self.observer)
        completion = DispatchCompletion(
            self.state,
            journal,
            limiter,
            self.release,
            clock=self.clock,
            observer=self.observer,
        )
        return DispatchInvoice(
            self.state,
            journal,
            limiter,
            receiver,
            completion=completion,
            clock=self.clock,
            observer=self.observer,
            faults=faults or MemoryFaultInjector(),
        )

    def admit(
        self, sequential: int, *, issue_date: str = "10/12/2026", external_id: str | None = None
    ) -> str:
        body = BODY.replace("000001042", f"{sequential:09d}").replace("10/12/2026", issue_date)
        sale = external_id or f"sale-{sequential}"
        body = body.replace("sale-test", sale)
        answer = self.invoice.post(SCOPE, f"request-{sale}", body)
        assert answer.status_code == 202
        return answer.headers["Location"].rsplit("/", 1)[-1]

    def attributes(self, key: StateKey) -> dict[str, StateValue]:
        record = self.state.get_strong(key)
        assert record is not None
        return record.attributes

    def intents(self, document_id: str) -> tuple[StateKey, ...]:
        query = StateRange(f"DOC#{document_id}", "INTENT#", "INTENT#~")
        return tuple(item.key for item in self.state.query_strong(query, limit=10).items)

    def process(self, key: StateKey) -> OutboxEffectOutcome:
        return self.worker.process(key, SCOPE.environment, INITIAL_REVISION)

    def start(self, document_id: str) -> OutboxEffectOutcome:
        (intent,) = self.intents(document_id)
        assert self.outbox.publish_pending(intent, SCOPE.environment)
        return self.process(intent)

    def assert_delayed_intent(self, intent: StateKey, delay: timedelta) -> None:
        message = self.queue.messages()[-1]
        assert message.resource_id == intent.partition_key.removeprefix("DOC#")
        assert message.intent_id == intent.sort_key.removeprefix("INTENT#")
        assert self.queue.delays()[-1] == delay.total_seconds()

    def active_gap(self) -> tuple[str, StateKey]:
        self.initializer.execute(SERIES, CUT)
        waiting = self.admit(1043)
        (intent,) = self.intents(waiting)
        assert self.start(waiting) == OutboxEffectOutcome.RETRY
        self.assert_delayed_intent(intent, ORDER_HOLD_MAX)
        self.clock.advance(ORDER_HOLD_MAX)
        assert self.process(intent) == OutboxEffectOutcome.RETRY
        return waiting, intent

    def resolve(
        self,
        resolution: GapResolution,
        identifier: str,
        *,
        reference: str = "void-fixture",
        sequential: int = 1042,
    ) -> HttpResponse:
        fields = {"resolution": resolution, "gapResolutionId": identifier, "sequential": sequential}
        if resolution == GapResolution.SKIP_AND_CONTINUE:
            fields.update({"cause": "VOIDED_IN_ERP", "erpReference": reference})
        return self.gaps.handle(SCOPE, HttpRequest("POST", GAP_PATH, {}, json.dumps(fields)))


@pytest.fixture
def rig() -> SeriesTestRig:
    return SeriesTestRig()


@pytest.mark.arch("P-01")
def test_restart_after_discarded_first_response_reuses_one_fiscal_identity(
    acceptance_stores: AcceptanceStores,
) -> None:
    runtime = SeriesTestRig(acceptance_stores)
    assert runtime.initializer.execute(SERIES, CUT)
    original = runtime.invoice.post(SCOPE, "transport-before-restart", BODY)
    assert original.status_code == 202
    restarted = _client(runtime.objects, runtime.state, MemoryFaultInjector(), runtime.clock)
    replay = restarted.post(SCOPE, "transport-after-restart", BODY)
    assert replay.status_code == 202 and replay.headers.get("Idempotent-Replay") == "true"
    document = json.loads(replay.body)["id"]
    assert document == json.loads(original.body)["id"]
    assert len(runtime.state.query_strong(FEED_EVENTS, limit=10).items) == 1
    assert runtime.start(document) == OutboxEffectOutcome.APPLIED
    original_key = runtime.attributes(document_header_key(document))["accessKey"]
    again = restarted.post(SCOPE, "transport-after-claim", BODY)
    assert again.status_code == 202 and json.loads(again.body)["id"] == document
    assert runtime.attributes(document_header_key(document))["accessKey"] == original_key
    assert runtime.objects.list_prefix(SERIES.claim(1042), limit=2).objects
    events = runtime.state.query_strong(FEED_EVENTS, limit=10).items
    assert len(events) == 2


@pytest.mark.arch("§7.2")
def test_initialize_series_is_idempotent_and_rejects_a_different_cut(rig: SeriesTestRig) -> None:
    assert rig.initializer.execute(SERIES, CUT)
    assert not rig.initializer.execute(SERIES, CUT)
    with pytest.raises(SeriesError, match=SeriesErrorCode.ALREADY_INITIALIZED):
        rig.initializer.execute(SERIES, SeriesCut(0, None, "other-cut"))
    counter = rig.attributes(SERIES.counter)
    assert counter == {
        "nextToDispatch": 1042,
        "lastDispatchedDate": "2026-12-10",
        "turnVersion": 0,
        "frozen": False,
        "initializedFrom": CUT.to_record(),
    }


@pytest.mark.arch("§7.2")
def test_turn_waits_with_series_not_initialized_and_continues_after_initialization(
    rig: SeriesTestRig,
) -> None:
    document = rig.admit(1042)
    assert rig.start(document) == OutboxEffectOutcome.RETRY
    (intent,) = rig.intents(document)
    header = rig.attributes(document_header_key(document))
    assert header["fiscalStatus"] == FiscalStatus.ACCEPTED
    assert header["errorCode"] == SeriesErrorCode.NOT_INITIALIZED
    assert rig.attributes(intent)["state"] == IntentStatus.PUBLISHED
    assert rig.observer.metrics == [SERIES_NOT_INITIALIZED_METRIC]
    assert rig.state.get_strong(SERIES.counter) is None

    rig.initializer.execute(SERIES, CUT)
    rig.assert_delayed_intent(intent, ORDER_HOLD_MAX)
    rig.clock.advance(ORDER_HOLD_MAX)
    assert rig.process(intent) == OutboxEffectOutcome.APPLIED
    assert rig.attributes(intent)["state"] == IntentStatus.DONE
    resumed = rig.attributes(document_header_key(document))
    assert resumed["fiscalStatus"] == FiscalStatus.NUMBER_CLAIMED
    assert "errorCode" not in resumed


@pytest.mark.arch("§7.2")
def test_hold_expiry_keeps_order_hold_when_previous_number_is_admitted(rig: SeriesTestRig) -> None:
    rig.initializer.execute(SERIES, CUT)
    first = rig.admit(1042)
    waiting = rig.admit(1043)
    (intent,) = rig.intents(waiting)
    assert rig.start(waiting) == OutboxEffectOutcome.RETRY
    rig.clock.advance(ORDER_HOLD_MAX)

    assert rig.process(intent) == OutboxEffectOutcome.RETRY
    header = rig.attributes(document_header_key(waiting))
    assert header["fiscalStatus"] == FiscalStatus.ORDER_HOLD
    assert "openGap" not in rig.attributes(SERIES.counter)
    assert rig.attributes(SERIES.number(1042)) == {"documentId": first}


@pytest.mark.arch("§7.2")
def test_hold_expiry_opens_gap_when_previous_number_is_not_admitted(rig: SeriesTestRig) -> None:
    waiting, _intent = rig.active_gap()

    assert rig.attributes(SERIES.counter)["openGap"] == 1042
    assert (
        rig.attributes(document_header_key(waiting))["fiscalStatus"]
        == FiscalStatus.GAP_DECISION_REQUIRED
    )
    events = rig.state.query_strong(FEED_EVENTS, limit=10).items
    last = events[-1]
    assert last.attributes["documentId"] == waiting
    assert last.attributes["fiscalStatus"] == FiscalStatus.GAP_DECISION_REQUIRED
    assert last.attributes["missingSequential"] == 1042
    assert last.key.sort_key == f"SEQ#{len(events):020d}"


@pytest.mark.arch("P-14")
def test_skip_and_continue_voids_number_and_later_arrival_conflicts(rig: SeriesTestRig) -> None:
    waiting, original_intent = rig.active_gap()
    assert rig.resolve(GapResolution.WAIT, "gap-wait").status_code == 202
    waiting_header = rig.attributes(document_header_key(waiting))
    assert waiting_header["fiscalStatus"] == FiscalStatus.ORDER_HOLD
    assert rig.claims.read(SERIES.claim(1042)) is None
    assert rig.process(original_intent) == OutboxEffectOutcome.RETRY
    rig.clock.advance(ORDER_HOLD_MAX)
    assert rig.process(original_intent) == OutboxEffectOutcome.RETRY
    assert (
        rig.attributes(document_header_key(waiting))["fiscalStatus"]
        == FiscalStatus.GAP_DECISION_REQUIRED
    )

    result = rig.resolve(GapResolution.SKIP_AND_CONTINUE, "gap-skip")
    assert result.status_code == 202
    assert rig.claims.read(SERIES.claim(1042)) == {
        "outcome": VOIDED,
        "gapResolutionId": "gap-skip",
        "cause": "VOIDED_IN_ERP",
        "erpReference": "void-fixture",
        "clientId": SCOPE.client_id,
        "at": rig.clock.now().isoformat(),
    }
    (wake,) = tuple(key for key in rig.intents(waiting) if key != original_intent)
    assert rig.outbox.publish_pending(wake, SCOPE.environment)
    assert rig.process(wake) == OutboxEffectOutcome.APPLIED
    assert (
        rig.attributes(document_header_key(waiting))["fiscalStatus"] == FiscalStatus.NUMBER_CLAIMED
    )
    assert rig.attributes(SERIES.counter)["inFlightSeq"] == 1043

    late = rig.admit(1042)
    assert rig.start(late) == OutboxEffectOutcome.APPLIED
    late_header = rig.attributes(document_header_key(late))
    assert late_header["fiscalStatus"] == FiscalStatus.CONFLICT
    assert late_header["errorCode"] == SeriesErrorCode.ALREADY_CLAIMED


@pytest.mark.arch("§7.2")
def test_gap_resolution_replays_same_id_and_rejects_changed_content(rig: SeriesTestRig) -> None:
    rig.active_gap()
    assert rig.resolve(GapResolution.SKIP_AND_CONTINUE, "same-id").status_code == 202

    replay = rig.resolve(GapResolution.SKIP_AND_CONTINUE, "same-id")
    changed = rig.resolve(GapResolution.SKIP_AND_CONTINUE, "same-id", reference="different-void")
    assert replay.status_code == 202 and replay.headers["Idempotent-Replay"] == "true"
    assert changed.status_code == 409
    assert json.loads(changed.body)["code"] == SeriesErrorCode.BUSINESS_KEY_CONFLICT


@pytest.mark.arch("P-14")
def test_transmit_out_of_order_is_rejected_in_pilot(rig: SeriesTestRig) -> None:
    rig.active_gap()

    answer = rig.resolve(GapResolution.TRANSMIT_OUT_OF_ORDER, "out-of-order")

    assert answer.status_code == 422
    assert json.loads(answer.body)["code"] == SeriesErrorCode.RESOLUTION_NOT_ENABLED
    assert rig.attributes(SERIES.counter)["openGap"] == 1042
    assert rig.claims.read(SERIES.claim(1042)) is None


@pytest.mark.arch("P-14")
def test_p14_waiting_for_dispatch_slot_keeps_the_following_number_out(rig: SeriesTestRig) -> None:
    rig.initializer.execute(SERIES, CUT)
    first = rig.admit(1042)
    second = rig.admit(1043)
    (original,) = rig.intents(second)
    assert rig.start(first) == OutboxEffectOutcome.APPLIED
    hold = rig.attributes(SERIES.counter)
    attempt_id, version = hold["inFlightAttemptId"], hold["turnVersion"]
    assert isinstance(attempt_id, str) and type(version) is int
    simulated_calls: list[str] = []

    assert rig.start(second) == OutboxEffectOutcome.RETRY
    rig.clock.advance(ORDER_HOLD_MAX)
    assert rig.process(original) == OutboxEffectOutcome.RETRY
    if rig.attributes(document_header_key(second))["fiscalStatus"] == FiscalStatus.NUMBER_CLAIMED:
        simulated_calls.append(second)
    assert simulated_calls == []
    assert rig.claims.read(SERIES.claim(1043)) is None
    assert rig.attributes(SERIES.counter) == hold

    simulated_calls.append(first)
    receipt = TurnReceipt(SERIES, attempt_id, version, ReceptionStatus.RECEIVED)
    assert rig.release.execute(receipt)
    assert not rig.release.execute(receipt)
    (wake,) = tuple(key for key in rig.intents(second) if key != original)
    assert rig.outbox.publish_pending(wake, SCOPE.environment)
    assert rig.process(wake) == OutboxEffectOutcome.APPLIED
    assert rig.attributes(SERIES.counter)["inFlightSeq"] == 1043


@pytest.mark.arch("P-14")
def test_p14_decreasing_issue_date_reports_date_order_violation(rig: SeriesTestRig) -> None:
    rig.initializer.execute(SERIES, CUT)
    document = rig.admit(1042, issue_date="09/12/2026")

    assert rig.start(document) == OutboxEffectOutcome.APPLIED

    header = rig.attributes(document_header_key(document))
    assert header["fiscalStatus"] == FiscalStatus.CONFLICT
    assert header["errorCode"] == SeriesErrorCode.DATE_ORDER_VIOLATION
    assert rig.claims.read(SERIES.claim(1042)) is None
    assert rig.attributes(SERIES.counter)["nextToDispatch"] == 1042


@pytest.mark.arch("§7.2")
def test_gap_resolution_resumes_an_immutable_void_after_write_conflict(
    rig: SeriesTestRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.active_gap()
    reserve = rig.claims.reserve

    def reserve_and_interrupt(key: str, record: dict[str, JsonValue]) -> Mapping[str, JsonValue]:
        first_write = rig.objects.get(key) is None
        evidence = reserve(key, record)
        if first_write:
            rig.arm_write_conflicts(1)
        return evidence

    monkeypatch.setattr(rig.claims, "reserve", reserve_and_interrupt)
    interrupted = rig.resolve(
        GapResolution.SKIP_AND_CONTINUE, "recover-skip", reference="re\u0301f"
    )
    evidence = rig.objects.get(SERIES.claim(1042))
    assert interrupted.status_code == 503
    assert evidence is not None
    assert rig.attributes(SERIES.counter)["openGap"] == 1042
    changed = rig.resolve(GapResolution.WAIT, "recover-skip")
    assert changed.status_code == 409
    assert json.loads(changed.body)["code"] == SeriesErrorCode.BUSINESS_KEY_CONFLICT

    assert (
        rig.resolve(GapResolution.SKIP_AND_CONTINUE, "recover-skip", reference="réf").status_code
        == 202
    )
    assert rig.objects.get(SERIES.claim(1042)) == evidence
    assert rig.attributes(SERIES.counter)["nextToDispatch"] == 1043
    assert "openGap" not in rig.attributes(SERIES.counter)


@pytest.mark.arch("§7.2")
def test_adjudication_resumes_the_same_claim_after_write_conflict(rig: SeriesTestRig) -> None:
    rig.initializer.execute(SERIES, CUT)
    document = rig.admit(1042)
    (intent,) = rig.intents(document)
    assert rig.outbox.publish_pending(intent, SCOPE.environment)
    rig.arm_write_conflicts(1)

    assert rig.process(intent) == OutboxEffectOutcome.RETRY
    evidence = rig.objects.get(SERIES.claim(1042))
    assert evidence is not None
    assert "inFlightSeq" not in rig.attributes(SERIES.counter)
    assert rig.attributes(intent)["state"] == IntentStatus.PUBLISHED

    assert rig.process(intent) == OutboxEffectOutcome.APPLIED
    assert rig.objects.get(SERIES.claim(1042)) == evidence
    assert rig.attributes(SERIES.counter)["inFlightSeq"] == 1042


@pytest.mark.arch("§7.2")
def test_predecessor_taking_turn_closes_a_gap_before_erp_resolution(rig: SeriesTestRig) -> None:
    waiting, _intent = rig.active_gap()
    predecessor = rig.admit(1042)

    assert rig.start(predecessor) == OutboxEffectOutcome.APPLIED

    assert "openGap" not in rig.attributes(SERIES.counter)
    assert rig.attributes(document_header_key(waiting))["fiscalStatus"] == FiscalStatus.ORDER_HOLD
    rejected = rig.resolve(GapResolution.SKIP_AND_CONTINUE, "late-skip")
    assert rejected.status_code == 409
    assert json.loads(rejected.body)["code"] == SeriesErrorCode.GAP_NOT_OPEN


@pytest.mark.arch("§7.2")
def test_duplicate_cannot_claim_before_the_indexed_document(rig: SeriesTestRig) -> None:
    rig.initializer.execute(SERIES, CUT)
    original = rig.admit(1042)
    duplicate = rig.admit(1042, external_id="duplicate-fixture")

    assert rig.start(duplicate) == OutboxEffectOutcome.APPLIED
    assert rig.claims.read(SERIES.claim(1042)) is None
    assert (
        rig.attributes(document_header_key(duplicate))["errorCode"]
        == SeriesErrorCode.ALREADY_CLAIMED
    )
    assert rig.start(original) == OutboxEffectOutcome.APPLIED
    assert rig.claims.read(SERIES.claim(1042)) == {"outcome": "CLAIMED", "documentId": original}


@pytest.mark.arch("§7.2")
@pytest.mark.parametrize("reference", [" surrounded ", "test@example.invalid"])
def test_skip_rejects_a_non_opaque_erp_reference(rig: SeriesTestRig, reference: str) -> None:
    rig.active_gap()

    answer = rig.resolve(GapResolution.SKIP_AND_CONTINUE, "bad-reference", reference=reference)

    assert answer.status_code == 400
    assert rig.claims.read(SERIES.claim(1042)) is None


@pytest.mark.arch("§6.1")
def test_successive_gaps_publish_distinct_missing_numbers(rig: SeriesTestRig) -> None:
    rig.initializer.execute(SERIES, CUT)
    waiting = rig.admit(1044)
    (original,) = rig.intents(waiting)
    assert rig.start(waiting) == OutboxEffectOutcome.RETRY
    rig.clock.advance(ORDER_HOLD_MAX)
    assert rig.process(original) == OutboxEffectOutcome.RETRY
    assert rig.resolve(GapResolution.SKIP_AND_CONTINUE, "skip-first").status_code == 202
    (wake,) = tuple(key for key in rig.intents(waiting) if key != original)
    assert rig.outbox.publish_pending(wake, SCOPE.environment)

    assert rig.process(wake) == OutboxEffectOutcome.RETRY
    assert rig.process(wake) == OutboxEffectOutcome.RETRY

    events = rig.state.query_strong(FEED_EVENTS, limit=10).items
    assert tuple(
        (event.attributes["fiscalStatus"], event.attributes.get("missingSequential"))
        for event in events
    ) == (
        (FiscalStatus.ACCEPTED, None),
        (FiscalStatus.ORDER_HOLD, None),
        (FiscalStatus.GAP_DECISION_REQUIRED, 1042),
        (FiscalStatus.GAP_DECISION_REQUIRED, 1043),
    )
    assert rig.attributes(SERIES.counter)["openGap"] == 1043


@pytest.mark.arch("§7.2")
@pytest.mark.parametrize("resolution", [GapResolution.WAIT, GapResolution.SKIP_AND_CONTINUE])
def test_gap_resolution_for_another_sequential_returns_gap_not_open(
    rig: SeriesTestRig, resolution: GapResolution
) -> None:
    rig.active_gap()
    counter = rig.attributes(SERIES.counter)

    answer = rig.resolve(resolution, "wrong-number", sequential=1043)

    assert answer.status_code == 409
    assert json.loads(answer.body)["code"] == SeriesErrorCode.GAP_NOT_OPEN
    assert rig.objects.get(SERIES.claim(1043)) is None
    assert rig.attributes(SERIES.counter) == counter
    assert rig.state.get_strong(StateKey(SERIES.partition, "GAPRES#wrong-number")) is None


@pytest.mark.arch("§7.2")
def test_skip_with_new_id_rejects_a_void_left_by_another_resolution(
    rig: SeriesTestRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.active_gap()
    reserve = rig.claims.reserve

    def reserve_and_interrupt(key: str, record: dict[str, JsonValue]) -> Mapping[str, JsonValue]:
        first_write = rig.objects.get(key) is None
        evidence = reserve(key, record)
        if first_write:
            rig.arm_write_conflicts(1)
        return evidence

    monkeypatch.setattr(rig.claims, "reserve", reserve_and_interrupt)
    assert rig.resolve(GapResolution.SKIP_AND_CONTINUE, "first-skip").status_code == 503
    evidence = rig.objects.get(SERIES.claim(1042))
    assert evidence is not None

    answer = rig.resolve(GapResolution.SKIP_AND_CONTINUE, "second-skip", reference="other-void")

    assert answer.status_code == 409
    assert json.loads(answer.body)["code"] == SeriesErrorCode.GAP_NOT_OPEN
    assert rig.objects.get(SERIES.claim(1042)) == evidence
    assert rig.attributes(SERIES.counter)["openGap"] == 1042
    assert rig.resolve(GapResolution.SKIP_AND_CONTINUE, "first-skip").status_code == 202
    assert rig.attributes(SERIES.counter)["nextToDispatch"] == 1043


@pytest.mark.arch("§7.2")
@pytest.mark.parametrize("case", ["stale-attempt", "stale-version", "unclassified-return"])
def test_release_ignores_a_receipt_that_does_not_advance_the_current_attempt(
    rig: SeriesTestRig, case: str
) -> None:
    rig.initializer.execute(SERIES, CUT)
    first = rig.admit(1042)
    second = rig.admit(1043)
    assert rig.start(first) == OutboxEffectOutcome.APPLIED
    counter = rig.attributes(SERIES.counter)
    attempt, version = counter["inFlightAttemptId"], counter["turnVersion"]
    assert isinstance(attempt, str) and type(version) is int
    receipt = TurnReceipt(
        SERIES,
        f"{attempt}stale" if case == "stale-attempt" else attempt,
        version - 1 if case == "stale-version" else version,
        ReceptionStatus.RETURNED if case == "unclassified-return" else ReceptionStatus.RECEIVED,
    )

    assert not rig.release.execute(receipt)
    assert rig.attributes(SERIES.counter) == counter
    assert len(rig.intents(second)) == 1


@pytest.mark.arch("§7.2")
def test_wait_restarts_the_hold_window_before_reporting_the_gap_again(rig: SeriesTestRig) -> None:
    waiting, intent = rig.active_gap()
    assert rig.resolve(GapResolution.WAIT, "restart-hold").status_code == 202

    assert rig.process(intent) == OutboxEffectOutcome.RETRY
    assert rig.attributes(document_header_key(waiting))["fiscalStatus"] == FiscalStatus.ORDER_HOLD
    assert SERIES_GAP_STILL_OPEN_METRIC not in rig.observer.metrics

    rig.assert_delayed_intent(intent, ORDER_HOLD_MAX)
    rig.clock.advance(ORDER_HOLD_MAX)
    assert rig.process(intent) == OutboxEffectOutcome.RETRY
    assert (
        rig.attributes(document_header_key(waiting))["fiscalStatus"]
        == FiscalStatus.GAP_DECISION_REQUIRED
    )
    assert rig.observer.metrics.count(SERIES_GAP_STILL_OPEN_METRIC) == 1


@pytest.mark.arch("§7.2")
def test_conflicted_predecessor_opens_gap_for_erp_decision(rig: SeriesTestRig) -> None:
    rig.initializer.execute(SERIES, CUT)
    predecessor = rig.admit(1042, issue_date="09/12/2026")
    assert rig.start(predecessor) == OutboxEffectOutcome.APPLIED
    conflict = rig.attributes(document_header_key(predecessor))
    assert conflict["fiscalStatus"] == FiscalStatus.CONFLICT
    assert conflict["errorCode"] == SeriesErrorCode.DATE_ORDER_VIOLATION

    waiting = rig.admit(1043)
    (intent,) = rig.intents(waiting)
    assert rig.start(waiting) == OutboxEffectOutcome.RETRY
    rig.clock.advance(ORDER_HOLD_MAX)
    assert rig.process(intent) == OutboxEffectOutcome.RETRY

    assert (
        rig.attributes(document_header_key(waiting))["fiscalStatus"]
        == FiscalStatus.GAP_DECISION_REQUIRED
    )
    assert rig.attributes(SERIES.counter)["openGap"] == 1042
    event = rig.state.query_strong(FEED_EVENTS, limit=10).items[-1]
    assert event.attributes["missingSequential"] == 1042

    assert rig.resolve(GapResolution.SKIP_AND_CONTINUE, "skip-conflicted").status_code == 202
    claim = rig.claims.read(SERIES.claim(1042))
    assert claim is not None and claim["outcome"] == VOIDED
    (wake,) = tuple(key for key in rig.intents(waiting) if key != intent)
    assert rig.outbox.publish_pending(wake, SCOPE.environment)
    assert rig.process(wake) == OutboxEffectOutcome.APPLIED
    assert (
        rig.attributes(document_header_key(waiting))["fiscalStatus"] == FiscalStatus.NUMBER_CLAIMED
    )
    assert rig.attributes(SERIES.counter)["inFlightSeq"] == 1043


@pytest.mark.arch("§9 P-10")
def test_blocked_client_is_retried_before_taking_the_turn(rig: SeriesTestRig) -> None:
    rig.initializer.execute(SERIES, CUT)
    document = rig.admit(1042)
    profile = StateKey(f"CLIENT#{SCOPE.client_id}", "PROFILE")
    rig.state.transact((StatePut(StateItem(profile, {"disabledAt": int(START.timestamp())})),))
    before = rig.attributes(document_header_key(document))
    counter = rig.attributes(SERIES.counter)

    assert rig.start(document) == OutboxEffectOutcome.RETRY
    assert rig.attributes(document_header_key(document)) == before
    assert rig.attributes(SERIES.counter) == counter
    assert rig.claims.read(SERIES.claim(1042)) is None
    assert "DispatchBlockedByClient" in rig.observer.metrics
    (intent,) = rig.intents(document)
    rig.assert_delayed_intent(intent, CLIENT_BLOCK_RETRY)
    rig.state.transact((StatePut(StateItem(profile, {})),))
    rig.clock.advance(CLIENT_BLOCK_RETRY)
    assert rig.process(intent) == OutboxEffectOutcome.APPLIED


@pytest.mark.arch("§9 P-10")
def test_missing_client_binding_blocks_without_claiming(rig: SeriesTestRig) -> None:
    rig.initializer.execute(SERIES, CUT)
    document = rig.admit(1042)
    key = document_header_key(document)
    fields = rig.attributes(key)
    del fields["clientId"]
    rig.state.transact((StatePut(StateItem(key, fields)),))

    assert rig.start(document) == OutboxEffectOutcome.RETRY
    assert "MissingClientBinding" in rig.observer.metrics
    assert rig.claims.read(SERIES.claim(1042)) is None


@pytest.mark.arch("§7.2")
def test_revocation_does_not_strand_an_already_written_claim(rig: SeriesTestRig) -> None:
    rig.initializer.execute(SERIES, CUT)
    document = rig.admit(1042)
    (intent,) = rig.intents(document)
    assert rig.outbox.publish_pending(intent, SCOPE.environment)
    rig.arm_write_conflicts(1)
    assert rig.process(intent) == OutboxEffectOutcome.RETRY
    claim = rig.objects.get(SERIES.claim(1042))
    assert claim is not None

    profile = StateKey(f"CLIENT#{SCOPE.client_id}", "PROFILE")
    rig.state.transact((StatePut(StateItem(profile, {"disabledAt": int(START.timestamp())})),))
    rig.clock.advance(timedelta(seconds=31))

    assert rig.process(intent) == OutboxEffectOutcome.APPLIED
    assert rig.objects.get(SERIES.claim(1042)) == claim
    assert (
        rig.attributes(document_header_key(document))["fiscalStatus"] == FiscalStatus.NUMBER_CLAIMED
    )


@pytest.mark.arch("§9 P-10")
def test_client_without_profile_blocks_without_claiming(rig: SeriesTestRig) -> None:
    rig.initializer.execute(SERIES, CUT)
    document = rig.admit(1042)
    profile = StateKey(f"CLIENT#{SCOPE.client_id}", "PROFILE")
    rig.state.transact((StateDelete(profile),))

    assert rig.start(document) == OutboxEffectOutcome.RETRY
    assert rig.claims.read(SERIES.claim(1042)) is None


@pytest.mark.arch("§9 P-10")
def test_client_check_failure_retries_with_its_own_metric(
    rig: SeriesTestRig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig.initializer.execute(SERIES, CUT)
    document = rig.admit(1042)
    profile = StateKey(f"CLIENT#{SCOPE.client_id}", "PROFILE")
    read = rig.state.get_strong

    def unavailable(key: StateKey) -> StateItem | None:
        if key == profile:
            raise OSError("fixture")
        return read(key)

    monkeypatch.setattr(rig.state, "get_strong", unavailable)

    assert rig.start(document) == OutboxEffectOutcome.RETRY
    assert rig.claims.read(SERIES.claim(1042)) is None
    assert "ClientCheckUnavailable" in rig.observer.metrics
    assert "DispatchBlockedByClient" not in rig.observer.metrics
    (intent,) = rig.intents(document)
    rig.assert_delayed_intent(intent, CLIENT_BLOCK_RETRY)


@pytest.mark.arch("§7.1 §7.2")
@pytest.mark.parametrize(
    "fault", ["missing", "issuer", "environment", "future", "malformed", "seriesKey", "issueDate"]
)
def test_turn_without_proof_of_a_newer_revision_stays_retryable(
    rig: SeriesTestRig, fault: str
) -> None:
    document = rig.admit(CUT.sequential + 1)
    header = document_header_key(document)
    fields = rig.attributes(header)
    fields["revision"] = INITIAL_REVISION + 1
    if fault == "issuer":
        fields["issuerId"] = "other"
    if fault == "environment":
        fields["fiscalEnvironment"] = FiscalEnvironment.PRODUCTION
    if fault == "future":
        fields["revision"] = INITIAL_REVISION
    if fault == "malformed":
        fields.pop("seriesKey")
    if fault in {"seriesKey", "issueDate"}:
        fields[fault] = "invalid"
    write = StateDelete(header) if fault == "missing" else StatePut(StateItem(header, fields))
    rig.state.transact((write,))
    (intent,) = rig.intents(document)
    revision = INITIAL_REVISION + 1 if fault == "future" else INITIAL_REVISION
    if fault == "future":
        changed = {**rig.attributes(intent), "revision": revision}
        rig.state.transact((StatePut(StateItem(intent, changed)),))
    assert rig.outbox.publish_pending(intent, SCOPE.environment)
    assert rig.worker.process(intent, SCOPE.environment, revision) == OutboxEffectOutcome.RETRY
    rig.assert_delayed_intent(intent, ORDER_HOLD_MAX)
