import json
from datetime import UTC, datetime, timedelta

import pytest

from invoicing.application.admission.admission_activator import AdmissionActivator
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_reconciler import (
    AFTER_ABANDONMENT_DECISION,
    AdmissionReconciler,
)
from invoicing.application.admission.admission_records import admission_state_key
from invoicing.application.admission.admission_service import (
    AFTER_ANCHOR,
    AFTER_COMMIT,
    AFTER_RESERVATION,
)
from invoicing.application.admission.admission_state import AdmissionState
from invoicing.application.due_index import due_shard
from invoicing.application.due_reconciler import DueReconciler
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.domain.hashing.admission_key import AdmissionKey
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.objects.stored_object import StoredObject
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.due_page import DuePage
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore
from tests.acceptance.test_invoice_admission import (
    BODY,
    BUSINESS_KEY,
    FEED_EVENTS,
    SCOPE,
    _anchor_id,
    _client,
    _intents,
    _journal_root,
)
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_queue import MemoryQueue
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver
from tests.integration.acceptance_stores import AcceptanceStores

RESERVATION_LIFETIME = timedelta(minutes=15)


@pytest.fixture
def clock() -> MemoryClock:
    return MemoryClock(datetime(2026, 12, 10, tzinfo=UTC))


@pytest.fixture
def state() -> MemoryStateStore:
    return MemoryStateStore()


@pytest.fixture
def journal() -> MemoryObjectStore:
    return MemoryObjectStore()


def _admission_key(transport_key: str) -> str:
    return AdmissionKey(
        SCOPE.environment, SCOPE.issuer_id, SCOPE.client_id, "INVOICE", transport_key
    ).encode()


def _stop_admission(
    journal: ObjectStore, state: StateStore, clock: MemoryClock, point: FaultPoint
) -> str:
    handler = _client(journal, state, MemoryFaultInjector(frozenset({point})), clock)
    with pytest.raises(InjectedFault):
        handler.post(SCOPE, "request-alpha", BODY)
    return _anchor_id(journal)


def _reconcile(
    journal: MemoryObjectStore,
    state: MemoryStateStore,
    clock: MemoryClock,
    faults: MemoryFaultInjector | None = None,
) -> None:
    faults = faults or MemoryFaultInjector()
    admissions = AdmissionReconciler(
        state, journal, clock, faults, observer=RecordingTransitionObserver()
    )
    outbox = OutboxPublisher(
        state,
        MemoryQueue(),
        clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=RecordingTransitionObserver(),
    )
    reconciler = DueReconciler(state, admissions, outbox, clock)
    key = _admission_key("request-alpha")
    reconciler.reconcile_shard(SCOPE.environment, due_shard(SCOPE.environment, key))


def _record(state: MemoryStateStore) -> dict[str, object]:
    item = state.get_strong(admission_state_key(_admission_key("request-alpha")))
    assert item is not None
    return dict(item.attributes)


def _stop_loser(
    journal: MemoryObjectStore, state: MemoryStateStore, clock: MemoryClock
) -> InvoiceHandler:
    loser = _client(journal, state, MemoryFaultInjector(frozenset({AFTER_ANCHOR})), clock)
    with pytest.raises(InjectedFault):
        loser.post(SCOPE, "request-loser", BODY)
    return loser


@pytest.mark.arch("§4.1")
@pytest.mark.arch("§7.1")
def test_reconciler_abandons_pending_admission_after_due(
    journal: MemoryObjectStore, state: MemoryStateStore, clock: MemoryClock
) -> None:
    original = _stop_admission(journal, state, clock, AFTER_RESERVATION)
    record = _record(state)
    assert record["dueShard"] == due_shard(SCOPE.environment, _admission_key("request-alpha"))
    assert record["dueAt"] == int((clock.now() + RESERVATION_LIFETIME).timestamp() * 1000)
    clock.advance(RESERVATION_LIFETIME + timedelta(milliseconds=1))

    _reconcile(journal, state, clock)

    decision = journal.get(f"{_journal_root('request-alpha')}/decision.json")
    assert decision is not None and json.loads(decision.content) == {
        "outcome": "ABANDONED",
        "at": clock.now().isoformat(),
    }
    assert state.get_strong(BUSINESS_KEY) is None
    record = _record(state)
    assert record["state"] == "ABANDONED" and {"dueShard", "dueAt"}.isdisjoint(record)
    header = state.get_strong(StateKey(f"DOC#{original}", "HEADER"))
    assert header is not None and header.attributes["fiscalStatus"] == "ABANDONED"
    assert _intents(state, original) == 0 and not state.query_strong(FEED_EVENTS, limit=10).items
    handler = _client(journal, state, MemoryFaultInjector(), clock)
    rejected = handler.post(SCOPE, "request-alpha", BODY)
    assert (
        rejected.status_code == 409 and json.loads(rejected.body)["code"] == "ADMISSION_ABANDONED"
    )
    accepted = handler.post(SCOPE, "request-beta", BODY)
    assert accepted.status_code == 202 and json.loads(accepted.body)["id"] != original


@pytest.mark.arch("§4.1")
@pytest.mark.arch("§7.1")
def test_reconciler_activates_committed_admission_instead_of_abandoning(
    journal: MemoryObjectStore, state: MemoryStateStore, clock: MemoryClock
) -> None:
    identifier = _stop_admission(journal, state, clock, AFTER_COMMIT)
    original = journal.get(f"{_journal_root('request-alpha')}/decision.json")
    clock.advance(RESERVATION_LIFETIME)

    _reconcile(journal, state, clock)
    _reconcile(journal, state, clock)

    assert original is not None and json.loads(original.content)["outcome"] == "COMMITTED"
    assert journal.get(f"{_journal_root('request-alpha')}/decision.json") == original
    record = _record(state)
    assert record["state"] == "ACTIVE" and {"dueShard", "dueAt"}.isdisjoint(record)
    assert _intents(state, identifier) == 1
    assert len(state.query_strong(FEED_EVENTS, limit=10).items) == 1


@pytest.mark.arch("§4.1 P-02(a)")
@pytest.mark.parametrize("point", (AFTER_RESERVATION, AFTER_COMMIT))
def test_activator_recovers_only_committed_admission_before_due(
    acceptance_stores: AcceptanceStores, clock: MemoryClock, point: FaultPoint
) -> None:
    state, journal = acceptance_stores.state, acceptance_stores.objects
    identifier = _stop_admission(journal, state, clock, point)
    activator = AdmissionActivator(
        AdmissionState(state, observer=RecordingTransitionObserver()),
        AdmissionJournal(journal),
        MemoryFaultInjector(),
    )
    key = admission_state_key(_admission_key("request-alpha"))

    committed = point == AFTER_COMMIT
    assert activator.activate(key, SCOPE.environment) == committed
    assert not activator.activate(key, SCOPE.environment)
    assert _intents(state, identifier) == int(committed)
    assert len(state.query_strong(FEED_EVENTS, limit=10).items) == int(committed)
    if not committed:
        assert all(
            not journal.list_prefix(prefix, limit=1).objects
            for prefix in ("claim/", "signed/", "attempts/")
        )


@pytest.mark.arch("§7.1")
def test_reconciler_ignores_unknown_projection_without_stopping_page(
    journal: MemoryObjectStore,
    state: MemoryStateStore,
    clock: MemoryClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _stop_admission(journal, state, clock, AFTER_RESERVATION)
    shard = due_shard(SCOPE.environment, _admission_key("request-alpha"))
    unrelated = StateItem(StateKey("UNKNOWN#demo", "DUE"), {"dueShard": shard, "dueAt": 1})
    state.transact((StatePut(unrelated),))
    clock.advance(RESERVATION_LIFETIME)

    _reconcile(journal, state, clock)

    assert "unknown_due_record" in caplog.messages
    assert state.get_strong(unrelated.key) == unrelated
    assert _record(state)["state"] == "ABANDONED"


@pytest.mark.arch("§4.1")
def test_reconciler_ignores_admission_before_due(
    journal: MemoryObjectStore,
    state: MemoryStateStore,
    clock: MemoryClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    identifier = _stop_admission(journal, state, clock, AFTER_RESERVATION)
    reservation = state.get_strong(BUSINESS_KEY)
    record = _record(state)
    clock.advance(RESERVATION_LIFETIME - timedelta(seconds=1))
    key = admission_state_key(_admission_key("request-alpha"))
    monkeypatch.setattr(state, "query_due", lambda _shard, _until, _cursor: DuePage((key,), None))

    _reconcile(journal, state, clock)

    assert journal.get(f"{_journal_root('request-alpha')}/decision.json") is None
    assert reservation is not None and state.get_strong(BUSINESS_KEY) == reservation
    assert _record(state) == record and _intents(state, identifier) == 0


@pytest.mark.arch("§4.1")
@pytest.mark.parametrize("interrupted", [False, True])
def test_superseded_loser_receives_abandoned_after_winner_abandoned(
    journal: MemoryObjectStore, state: MemoryStateStore, clock: MemoryClock, interrupted: bool
) -> None:
    loser = _stop_loser(journal, state, clock)
    winner_id = _stop_admission(journal, state, clock, AFTER_RESERVATION)
    pending = loser.post(SCOPE, "request-loser", BODY)
    assert pending.status_code == 409 and pending.headers["Retry-After"] == "1"
    losing_key = f"{_journal_root('request-loser')}/decision.json"
    losing_decision = journal.get(losing_key)
    assert losing_decision is not None
    assert json.loads(losing_decision.content) == {
        "outcome": "SUPERSEDED",
        "winnerId": winner_id,
        "at": clock.now().isoformat(),
    }
    clock.advance(RESERVATION_LIFETIME)

    if interrupted:
        with pytest.raises(InjectedFault):
            _reconcile(
                journal, state, clock, MemoryFaultInjector(frozenset({AFTER_ABANDONMENT_DECISION}))
            )
        assert state.get_strong(BUSINESS_KEY) is not None
    if not interrupted:
        _reconcile(journal, state, clock)

    abandoned = loser.post(SCOPE, "request-loser", BODY)
    assert abandoned.status_code == 409 and json.loads(abandoned.body) == {
        "code": "ADMISSION_ABANDONED"
    }
    assert "Retry-After" not in abandoned.headers
    assert journal.get(losing_key) == losing_decision
    _reconcile(journal, state, clock)
    assert state.get_strong(BUSINESS_KEY) is None


@pytest.mark.arch("§6.2")
def test_superseded_loser_uses_replacement_reservation_without_abandonment_evidence(
    journal: MemoryObjectStore,
    state: MemoryStateStore,
    clock: MemoryClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loser = _stop_loser(journal, state, clock)
    winner = _stop_admission(journal, state, clock, AFTER_RESERVATION)
    assert loser.post(SCOPE, "request-loser", BODY).headers["Retry-After"] == "1"
    successor = _client(journal, state, MemoryFaultInjector(), clock)
    read = journal.get
    winner_key = f"{_journal_root('request-alpha')}/decision.json"
    clock.advance(RESERVATION_LIFETIME)

    def interleave(key: str, *, version_id: str | None = None) -> StoredObject | None:
        snapshot = read(key, version_id=version_id)
        if key == winner_key:
            assert snapshot is None
            monkeypatch.setattr(journal, "get", read)
            _reconcile(journal, state, clock)
            assert successor.post(SCOPE, "request-beta", BODY).status_code == 202
        return snapshot

    monkeypatch.setattr(journal, "get", interleave)

    replay = loser.post(SCOPE, "request-loser", BODY)

    assert replay.status_code == 202 and replay.headers["Idempotent-Replay"] == "true"
    replacement = state.get_strong(BUSINESS_KEY)
    assert replacement is not None and replacement.attributes["resourceId"] != winner
    assert json.loads(replay.body)["id"] == replacement.attributes["resourceId"]


@pytest.mark.arch("§4.1")
def test_reconciler_never_deletes_reservation_owned_by_another_admission(
    journal: MemoryObjectStore, state: MemoryStateStore, clock: MemoryClock
) -> None:
    _stop_admission(journal, state, clock, AFTER_RESERVATION)
    replacement = StateItem(
        BUSINESS_KEY,
        {
            "state": "ACTIVE",
            "ownerAdmissionKey": _admission_key("request-beta"),
            "resourceId": "replacement-document",
            "payloadHash": "replacement-hash",
        },
    )
    state.transact((StatePut(replacement),))
    clock.advance(RESERVATION_LIFETIME + timedelta(milliseconds=1))
    reconciler = AdmissionReconciler(
        state, journal, clock, MemoryFaultInjector(), observer=RecordingTransitionObserver()
    )
    key = admission_state_key(_admission_key("request-alpha"))

    assert not reconciler.reconcile(key, SCOPE.environment)

    assert state.get_strong(BUSINESS_KEY) == replacement
    decision = journal.get(f"{_journal_root('request-alpha')}/decision.json")
    assert decision is not None and json.loads(decision.content) == {
        "outcome": "ABANDONED",
        "at": clock.now().isoformat(),
    }


@pytest.mark.arch("§1.1")
@pytest.mark.parametrize("candidate", ["admission", "intent"])
def test_reconcilers_skip_records_from_another_environment(
    journal: MemoryObjectStore, state: MemoryStateStore, clock: MemoryClock, candidate: str
) -> None:
    identifier = _stop_admission(journal, state, clock, AFTER_RESERVATION)
    faults = MemoryFaultInjector()
    accepted = _client(journal, state, faults, clock).post(
        SCOPE, "request-intent", BODY.replace("sale-test", "sale-intent")
    )
    assert accepted.status_code == 202
    intent_doc = json.loads(accepted.body)["id"]
    (intent,) = state.query_strong(
        StateRange(f"DOC#{intent_doc}", "INTENT#", "INTENT#~"), limit=2
    ).items
    admission_key = _admission_key("request-alpha")
    key = admission_state_key(admission_key)
    observed = (key, StateKey(f"DOC#{identifier}", "HEADER"), BUSINESS_KEY, intent.key)
    before = tuple(state.get_strong(record) for record in observed)
    clock.advance(RESERVATION_LIFETIME + timedelta(milliseconds=1))
    production = FiscalEnvironment.PRODUCTION
    queue = MemoryQueue()
    outbox = OutboxPublisher(
        state,
        queue,
        clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=RecordingTransitionObserver(),
    )

    if candidate == "admission":
        result = AdmissionReconciler(
            state, journal, clock, faults, observer=RecordingTransitionObserver()
        ).reconcile(key, production)
    else:
        result = outbox.reconcile(intent.key, production)

    assert result is False
    assert tuple(state.get_strong(record) for record in observed) == before
    assert queue.messages() == ()
    assert journal.get(f"{_journal_root('request-alpha')}/decision.json") is None
    assert (
        journal.get(f"admissions/{production}/{SCOPE.issuer_id}/{admission_key}/decision.json")
        is None
    )
