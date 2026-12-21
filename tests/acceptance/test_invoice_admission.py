import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from invoicing.application.admission.admission_activator import AdmissionActivator
from invoicing.application.admission.admission_error import UNAVAILABLE
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_service import (
    AFTER_ACTIVATION,
    AFTER_ANCHOR,
    AFTER_COMMIT,
    AFTER_RESERVATION,
    AdmissionService,
)
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.domain.hashing.admission_key import AdmissionKey
from invoicing.domain.hashing.canonical_json import PayloadValue
from invoicing.domain.hashing.scaled_decimal import ScaledDecimal
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver
from tests.integration.acceptance_stores import AcceptanceStores

SCOPE = AdmissionScope(
    "issuer-test", "client-test", FiscalEnvironment.CERTIFICATION, 7, "9999999999001"
)
BODY = (
    '{"documentType":"01","externalId":"sale-test","total":"12.50",'
    '"estab":"001","ptoEmi":"001","secuencial":"000001042","fechaEmision":"10/12/2026",'
    '"tipoIdentificacionComprador":"07","razonSocialComprador":"CONSUMIDOR FINAL",'
    '"identificacionComprador":"9999999999999","detalles":[{"codigoPrincipal":"SERVICE",'
    '"descripcion":"SERVICIO SINTETICO","cantidad":"1","precioUnitario":"12.50","descuento":"0",'
    '"impuestos":[{"codigo":"2","codigoPorcentaje":"0","tarifa":"0"}]}],'
    '"pagos":[{"formaPago":"01","total":"12.50"}]}'
)
BUSINESS_KEY = StateKey("ISSUER#issuer-test#CERTIFICATION", "EXT#sale-test")
FEED_KEY = StateKey("FEED#CERTIFICATION#issuer-test", "SEQ#00000000000000000001")
FEED_EVENTS = StateRange(FEED_KEY.partition_key, "SEQ#", "SEQ#99999999999999999999")
FEED_HEAD = StateKey(FEED_KEY.partition_key, "HEAD")


def _journal_root(transport_key: str) -> str:
    key = AdmissionKey("CERTIFICATION", "issuer-test", "client-test", "INVOICE", transport_key)
    return f"admissions/CERTIFICATION/issuer-test/{key.encode()}"


def _anchor_id(objects: ObjectStore, transport_key: str = "request-alpha") -> str:
    record = objects.get(f"{_journal_root(transport_key)}/anchor.json")
    assert record is not None
    identifier = json.loads(record.content)["id"]
    assert isinstance(identifier, str)
    return identifier


def _intents(store: StateStore, document_id: str) -> int:
    return len(
        store.query_strong(StateRange(f"DOC#{document_id}", "INTENT#", "INTENT#~"), limit=10).items
    )


def _client(
    objects: ObjectStore,
    state: StateStore,
    faults: MemoryFaultInjector,
    clock: MemoryClock | None = None,
) -> InvoiceHandler:
    instant = clock or MemoryClock(datetime(2026, 12, 10, tzinfo=UTC))
    return InvoiceHandler(
        AdmissionService(objects, state, instant, faults, observer=RecordingTransitionObserver()),
        _validate_invoice,
    )


def _validate_invoice(payload: PayloadValue) -> dict[str, PayloadValue]:
    if not isinstance(payload, dict) or not isinstance(total := payload.get("total"), str):
        raise ValueError("The synthetic invoice requires a decimal total")
    return {**payload, "total": ScaledDecimal(total, 2)}


@pytest.mark.arch("§4.1 P-02(a)(b)")
@pytest.mark.parametrize("point", [AFTER_ANCHOR, AFTER_RESERVATION, AFTER_COMMIT, AFTER_ACTIVATION])
def test_post_recovers_same_document_after_interruption(
    point: FaultPoint, acceptance_stores: AcceptanceStores
) -> None:
    objects, state = acceptance_stores.objects, acceptance_stores.state
    handler = _client(objects, state, MemoryFaultInjector(frozenset({point})))
    with pytest.raises(InjectedFault):
        handler.post(SCOPE, "request-alpha", BODY)
    identifier = _anchor_id(objects)
    assert _intents(state, identifier) == int(point == AFTER_ACTIVATION)
    assert (state.get_strong(FEED_KEY) is not None) == (point == AFTER_ACTIVATION)
    anchor = objects.get(f"{_journal_root('request-alpha')}/anchor.json")
    assert anchor is not None and anchor.tags["confirmed"] == str(point == AFTER_ACTIVATION).lower()
    read = handler.get(SCOPE, identifier)
    crossed_boundary = point in {AFTER_COMMIT, AFTER_ACTIVATION}
    assert read.status_code == (200 if crossed_boundary else 404)
    scope = replace(SCOPE, activation_generation=8)
    reply = handler.handle(
        scope,
        HttpRequest(
            "POST", "/v1/issuers/issuer-test/invoices", {"idempotency-key": "request-alpha"}, BODY
        ),
    )
    assert reply.status_code == 202
    assert json.loads(reply.body)["id"] == identifier
    assert reply.headers.get("Idempotent-Replay") == ("true" if crossed_boundary else None)
    assert reply.headers["Location"] == f"/v1/documents/{identifier}"
    assert _intents(state, identifier) == 1
    assert state.get_strong(FEED_KEY) is not None
    assert len(state.query_strong(FEED_EVENTS, limit=10).items) == 1
    header = state.get_strong(StateKey(f"DOC#{identifier}", "HEADER"))
    assert header is not None and header.attributes["activationGeneration"] == 7
    assert header.attributes["clientId"] == SCOPE.client_id
    confirmed_anchor = objects.get(anchor.reference.key, version_id=anchor.reference.version_id)
    assert confirmed_anchor is not None and confirmed_anchor.tags["confirmed"] == "true"
    assert confirmed_anchor.content == anchor.content


@pytest.mark.arch("§4.1 P-02(b)")
def test_direct_post_replay_recovers_commit_when_transport_loses_first_response(
    acceptance_stores: AcceptanceStores,
) -> None:
    objects, state = acceptance_stores.objects, acceptance_stores.state
    interrupted = _client(objects, state, MemoryFaultInjector(frozenset({AFTER_COMMIT})))
    with pytest.raises(InjectedFault):
        interrupted.post(SCOPE, "request-alpha", BODY)
    identifier = _anchor_id(objects)
    assert _intents(state, identifier) == 0

    restarted = _client(objects, state, MemoryFaultInjector())
    replay = restarted.post(SCOPE, "request-alpha", BODY)
    assert replay.status_code == 202 and replay.headers.get("Idempotent-Replay") == "true"
    assert json.loads(replay.body)["id"] == identifier
    assert _intents(state, identifier) == 1
    assert len(state.query_strong(FEED_EVENTS, limit=10).items) == 1


@pytest.mark.arch("§4.1")
@pytest.mark.arch("§6.2 P-02(c)")
def test_post_supersedes_interleaved_anchor_and_replays_winner(
    acceptance_stores: AcceptanceStores,
) -> None:
    objects, state = acceptance_stores.objects, acceptance_stores.state
    first = _client(objects, state, MemoryFaultInjector(frozenset({AFTER_ANCHOR})))
    with pytest.raises(InjectedFault):
        first.post(SCOPE, "request-alpha", BODY)
    second = _client(objects, state, MemoryFaultInjector(frozenset({AFTER_RESERVATION})))
    with pytest.raises(InjectedFault):
        second.post(SCOPE, "request-beta", BODY)
    loser = _anchor_id(objects)
    winner = _anchor_id(objects, "request-beta")
    pending = first.post(SCOPE, "request-alpha", BODY)
    assert pending.status_code == 409 and pending.headers["Retry-After"] == "1"
    assert json.loads(pending.body) == {"code": "ADMISSION_IN_PROGRESS"}
    assert _intents(state, winner) == 0
    accepted = second.post(SCOPE, "request-beta", BODY)
    replay = first.post(SCOPE, "request-alpha", BODY)
    assert accepted.status_code == replay.status_code == 202
    assert loser != winner and json.loads(replay.body)["id"] == winner
    assert replay.headers["Idempotent-Replay"] == "true"
    decision = objects.get(f"{_journal_root('request-alpha')}/decision.json")
    assert decision is not None
    assert json.loads(decision.content) == {
        "outcome": "SUPERSEDED",
        "winnerId": winner,
        "at": datetime(2026, 12, 10, tzinfo=UTC).isoformat(),
    }
    assert first.get(SCOPE, loser).status_code == 404
    assert _intents(state, winner) == 1 and _intents(state, loser) == 0


@pytest.mark.arch("§4.1")
def test_post_returns_retry_after_for_write_conflict_before_commit() -> None:
    objects, state = MemoryObjectStore(), MemoryStateStore()
    handler = _client(objects, state, MemoryFaultInjector())
    state.arm_write_conflicts(1)
    denied = handler.post(SCOPE, "request-alpha", BODY)
    identifier = _anchor_id(objects)
    assert denied.status_code == 409
    assert denied.headers["Retry-After"] == "1"
    assert json.loads(denied.body) == {"code": "ADMISSION_IN_PROGRESS"}
    assert objects.get(f"{_journal_root('request-alpha')}/decision.json") is None
    assert state.get_strong(BUSINESS_KEY) is None and state.get_strong(FEED_KEY) is None
    assert _intents(state, identifier) == 0
    accepted = handler.post(SCOPE, "request-alpha", BODY)
    replay = handler.post(SCOPE, "request-alpha", BODY)
    assert json.loads(accepted.body)["id"] == identifier
    assert accepted.status_code == replay.status_code == 202
    assert replay.headers["Idempotent-Replay"] == "true"
    assert _intents(state, identifier) == 1


@pytest.mark.arch("§4.1")
def test_post_preserves_commit_if_activation_conflicts() -> None:
    objects, state = MemoryObjectStore(), MemoryStateStore()
    handler = _client(objects, state, MemoryFaultInjector(frozenset({AFTER_RESERVATION})))
    with pytest.raises(InjectedFault):
        handler.post(SCOPE, "request-alpha", BODY)
    state.arm_write_conflicts(1)
    confirmed = handler.post(SCOPE, "request-alpha", BODY)
    identifier = _anchor_id(objects)
    assert confirmed.status_code == 202 and json.loads(confirmed.body)["id"] == identifier
    assert _intents(state, identifier) == 0
    replay = handler.post(SCOPE, "request-alpha", BODY)
    assert replay.headers["Idempotent-Replay"] == "true"
    assert _intents(state, identifier) == 1


@pytest.mark.arch("§4.1")
def test_post_honors_abandonment_during_final_reservation_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    objects, state = MemoryObjectStore(), MemoryStateStore()
    handler = _client(objects, state, MemoryFaultInjector(frozenset({AFTER_RESERVATION})))
    with pytest.raises(InjectedFault):
        handler.post(SCOPE, "request-alpha", BODY)
    read = state.get_strong
    reads = 0

    def interleave(key: StateKey) -> StateItem | None:
        nonlocal reads
        if key == BUSINESS_KEY:
            reads += 1
            if reads == 2:
                objects.put_if_absent(
                    f"{_journal_root('request-alpha')}/decision.json", b'{"outcome":"ABANDONED"}'
                )
                state.transact((StateDelete(BUSINESS_KEY),))
        return read(key)

    monkeypatch.setattr(state, "get_strong", interleave)
    identifier = _anchor_id(objects)
    reply = handler.post(SCOPE, "request-alpha", BODY)
    assert reply.status_code == 409
    assert json.loads(reply.body) == {"code": "ADMISSION_ABANDONED"}
    assert handler.get(SCOPE, identifier).status_code == 404
    assert _intents(state, identifier) == 0 and state.get_strong(FEED_KEY) is None


@pytest.mark.arch("§1.1")
def test_get_hides_an_admission_from_other_issuers_and_environments() -> None:
    handler = _client(MemoryObjectStore(), MemoryStateStore(), MemoryFaultInjector())
    accepted = handler.post(SCOPE, "request-alpha", BODY)
    document_path = accepted.headers["Location"]
    request = HttpRequest("GET", document_path, {})
    assert handler.handle(SCOPE, request).status_code == 200
    assert handler.handle(replace(SCOPE, issuer_id="issuer-other"), request).status_code == 404
    assert (
        handler.handle(
            replace(SCOPE, environment=FiscalEnvironment.PRODUCTION), request
        ).status_code
        == 404
    )


@pytest.mark.arch("Anexo 01 §A3")
def test_get_passes_opaque_document_identifier_to_the_lookup() -> None:
    state = MemoryStateStore()
    handler = _client(MemoryObjectStore(), state, MemoryFaultInjector())
    identifier = "aaaaaaaa-aaaa-5aaa-aaaa-aaaaaaaaaaaa"
    header = StateItem(
        StateKey(f"DOC#{identifier}", "HEADER"),
        {
            "issuerId": SCOPE.issuer_id,
            "fiscalEnvironment": SCOPE.environment,
            "admissionKey": "batch-admission",
            "externalId": "batch-row",
            "fiscalStatus": "ACCEPTED",
        },
    )
    state.transact((StatePut(header),))

    reply = handler.handle(SCOPE, HttpRequest("GET", f"/v1/documents/{identifier}", {}))

    assert reply.status_code == 200
    assert json.loads(reply.body)["id"] == identifier


@pytest.mark.arch("§6.2")
def test_post_replays_documents_past_transport_ttl_and_preserves_conflict_precedence() -> None:
    objects, state = MemoryObjectStore(), MemoryStateStore()
    clock = MemoryClock(datetime(2026, 12, 10, tzinfo=UTC))
    handler = _client(objects, state, MemoryFaultInjector(), clock)
    accepted = handler.post(SCOPE, "request-alpha", BODY)
    clock.advance(timedelta(days=31))
    key = AdmissionKey("CERTIFICATION", "issuer-test", "client-test", "INVOICE", "request-alpha")
    state.transact((StateDelete(StateKey(f"IDEM#{key.encode()}", "REQUEST")),))
    equivalent = BODY.replace("12.50", "12.5")
    same_key = handler.post(SCOPE, "request-alpha", equivalent)
    fresh_key = handler.post(SCOPE, "request-beta", equivalent)
    changed = BODY[:-1] + ',"reference":"different"}'
    transport_conflict = handler.post(SCOPE, "request-alpha", changed)
    business_conflict = handler.post(SCOPE, "request-beta", changed)
    assert (same_key.status_code, fresh_key.status_code) == (202, 202)
    assert same_key.headers["Idempotent-Replay"] == fresh_key.headers["Idempotent-Replay"] == "true"
    assert accepted.body == same_key.body == fresh_key.body
    assert objects.get(f"{_journal_root('request-beta')}/anchor.json") is None
    assert json.loads(transport_conflict.body)["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert json.loads(business_conflict.body)["code"] == "BUSINESS_KEY_CONFLICT"


@pytest.mark.arch("§6.2")
@pytest.mark.arch("§7.1")
def test_post_replays_active_business_key_after_journal_expiry() -> None:
    state, journal = MemoryStateStore(), MemoryObjectStore()
    original = _client(journal, state, MemoryFaultInjector()).post(SCOPE, "request-alpha", BODY)
    identifier = _anchor_id(journal)
    assert original.status_code == 202
    header = state.get_strong(StateKey(f"DOC#{identifier}", "HEADER"))
    reservation = state.get_strong(BUSINESS_KEY)
    assert header is not None and "expiresAt" not in header.attributes
    assert reservation is not None and "expiresAt" not in reservation.attributes
    expired = _client(MemoryObjectStore(), state, MemoryFaultInjector())

    replays = (
        expired.post(SCOPE, "request-beta", BODY),
        expired.post(SCOPE, "request-alpha", BODY),
    )

    assert all(reply.status_code == 202 for reply in replays)
    assert all(reply.headers["Idempotent-Replay"] == "true" for reply in replays)
    assert all(json.loads(reply.body)["id"] == identifier for reply in replays)
    conflict = expired.post(SCOPE, "request-beta", BODY.replace("12.50", "13.50"))
    assert conflict.status_code == 409
    assert json.loads(conflict.body)["code"] == "BUSINESS_KEY_CONFLICT"


def _assert_feed(state: MemoryStateStore, identifiers: tuple[str, ...]) -> None:
    assert tuple(
        (event.key.sort_key, event.attributes["documentId"])
        for event in state.query_strong(FEED_EVENTS, limit=10).items
    ) == tuple(
        (f"SEQ#{sequence:020d}", identifier)
        for sequence, identifier in enumerate(identifiers, start=1)
    )
    head = state.get_strong(FEED_HEAD)
    assert head is not None and head.attributes["lastSeq"] == len(identifiers)


@pytest.mark.arch("§6.1")
@pytest.mark.arch("§4.1")
def test_post_sequences_feed_and_recovers_activation_that_loses_the_feed_race(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = MemoryStateStore()
    handler = _client(MemoryObjectStore(), state, MemoryFaultInjector())

    def submit(sale: str) -> str:
        reply = handler.post(SCOPE, sale, BODY.replace("sale-test", sale))
        assert reply.status_code == 202
        identifier = json.loads(reply.body)["id"]
        assert isinstance(identifier, str)
        return identifier

    first, second = submit("sale-a"), submit("sale-b")
    _assert_feed(state, (first, second))
    strong_read = state.get_strong
    winner: str | None = None

    def interleave(key: StateKey) -> StateItem | None:
        nonlocal winner
        snapshot = strong_read(key)
        if key == FEED_HEAD:
            monkeypatch.setattr(state, "get_strong", strong_read)
            winner = submit("sale-d")
        return snapshot

    monkeypatch.setattr(state, "get_strong", interleave)
    delayed = submit("sale-c")
    assert winner is not None and _intents(state, delayed) == 0
    read = handler.get(SCOPE, delayed)
    assert read.status_code == 200 and json.loads(read.body)["fiscalStatus"] == "ACCEPTED"
    assert _intents(state, delayed) == 1
    _assert_feed(state, (first, second, winner, delayed))


@pytest.mark.arch("§4.1")
def test_post_refuses_commit_when_reservation_vanishes_before_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    journal, state = MemoryObjectStore(), MemoryStateStore()
    handler = _client(journal, state, MemoryFaultInjector(frozenset({AFTER_RESERVATION})))
    with pytest.raises(InjectedFault):
        handler.post(SCOPE, "request-alpha", BODY)
    strong_read = state.get_strong
    reads = 0

    def interleave(key: StateKey) -> StateItem | None:
        nonlocal reads
        if key == BUSINESS_KEY:
            reads += 1
            if reads == 2:
                state.transact((StateDelete(BUSINESS_KEY),))
        return strong_read(key)

    monkeypatch.setattr(state, "get_strong", interleave)
    reply = handler.post(SCOPE, "request-alpha", BODY)

    assert reply.status_code == 409 and reply.headers["Retry-After"] == "1"
    assert json.loads(reply.body) == {"code": "ADMISSION_IN_PROGRESS"}
    assert journal.get(f"{_journal_root('request-alpha')}/decision.json") is None
    assert _intents(state, _anchor_id(journal)) == 0
    assert not state.query_strong(FEED_EVENTS, limit=10).items


@pytest.mark.arch("§7.1")
def test_admission_persists_the_same_client_in_the_header_and_recovery_anchor() -> None:
    objects = MemoryObjectStore()
    store = MemoryStateStore()
    handler = _client(objects, store, MemoryFaultInjector())
    answer = handler.post(SCOPE, "request-alpha", BODY)
    assert answer.status_code == 202

    anchor = objects.get(f"{_journal_root('request-alpha')}/anchor.json")
    assert anchor is not None
    document = _anchor_id(objects)
    header = store.get_strong(StateKey(f"DOC#{document}", "HEADER"))
    assert header is not None
    assert (
        json.loads(anchor.content)["clientId"] == header.attributes["clientId"] == SCOPE.client_id
    )


@pytest.mark.arch("§4.1 §7.4.3")
def test_resolution_rejects_decision_digest_that_differs_from_anchor() -> None:
    objects, state = MemoryObjectStore(), MemoryStateStore()
    handler = _client(objects, state, MemoryFaultInjector(frozenset({AFTER_ANCHOR})))
    with pytest.raises(InjectedFault):
        handler.post(SCOPE, "request-alpha", BODY)
    identifier = _anchor_id(objects)
    content = {
        "outcome": "COMMITTED",
        "id": identifier,
        "hash": "b" * 64,
        "at": "2026-12-10T00:00:00Z",
    }
    objects.put_if_absent(
        f"{_journal_root('request-alpha')}/decision.json", json.dumps(content).encode()
    )
    with patch.object(AdmissionActivator, "apply", autospec=True) as activate:
        replay = handler.post(SCOPE, "request-alpha", BODY)
    assert replay.status_code == 503 and json.loads(replay.body)["code"] == UNAVAILABLE
    activate.assert_not_called()
    assert state.get_strong(BUSINESS_KEY) is None and not _intents(state, identifier)


@pytest.mark.arch("§4.1 §9")
def test_admission_pins_managed_policy_and_replays_after_custody_change() -> None:
    objects, store = MemoryObjectStore(), MemoryStateStore()
    handler = _client(objects, store, MemoryFaultInjector())
    managed = replace(SCOPE, custody=CustodyPolicy(version=4))
    issued = handler.post(managed, "request-alpha", BODY)
    assert issued.status_code == 202
    key = _journal_root("request-alpha").rsplit("/", 1)[-1]
    anchor = AdmissionJournal(objects).anchor(SCOPE.target, key)
    assert anchor is not None and anchor.custody == managed.custody
    header = store.get_strong(StateKey(f"DOC#{anchor.document_id}", "HEADER"))
    assert header is not None and CustodyPolicy.read(header.attributes) == managed.custody
    renewed = replace(SCOPE, custody=CustodyPolicy(version=5))
    replay = handler.post(renewed, "request-alpha", BODY)
    assert replay.headers["Location"] == issued.headers["Location"]


@pytest.mark.arch("§4.1 §9")
def test_admission_refuses_archived_custody_before_anchor() -> None:
    objects = MemoryObjectStore()
    handler = _client(objects, MemoryStateStore(), MemoryFaultInjector())
    historical = replace(SCOPE, custody=CustodyPolicy(version=2, archived=True))
    attempt = handler.post(historical, "request-alpha", BODY)
    assert attempt.status_code == 503
    assert objects.get(f"{_journal_root('request-alpha')}/anchor.json") is None


@pytest.mark.arch("§4.1 §9")
def test_historical_admission_replays_without_new_writes() -> None:
    objects, store = MemoryObjectStore(), MemoryStateStore()
    handler = _client(objects, store, MemoryFaultInjector())
    issued = handler.post(SCOPE, "request-alpha", BODY)
    path = f"{_journal_root('request-alpha')}/anchor.json"
    original = objects.get(path)
    assert original is not None and original.etag
    anchor = json.loads(original.content)
    anchor.update(signingCustody="CLIENT_MANAGED", custodyVersion=2)
    replacement = objects.put_if_match(path, json.dumps(anchor).encode(), original.etag)
    objects.set_tags(replacement, original.tags)
    header = store.get_strong(StateKey(f"DOC#{anchor['id']}", "HEADER"))
    assert header is not None
    header.attributes.update(signingCustody="CLIENT_MANAGED", custodyVersion=2)
    store.transact((StatePut(header, ()),))
    before = store.snapshot(), tuple(objects.versions("")), objects.get(path)
    with patch.object(objects, "set_tags", wraps=objects.set_tags) as tagging:
        replay = handler.post(SCOPE, "request-alpha", BODY)
    tagging.assert_not_called()
    assert replay.status_code == 202
    assert replay.headers["Location"] == issued.headers["Location"]
    assert before == (store.snapshot(), tuple(objects.versions("")), objects.get(path))
