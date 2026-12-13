import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from functools import reduce
from itertools import product, repeat

import pytest
from boto3 import Session

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.document_effects import append_feed
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.feed.change_feed import ChangeFeed
from invoicing.application.feed.feed_error import FeedError
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.series.gap_resolution import GapResolution
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.feed_handler import FeedHandler
from invoicing.handlers.http_request import HttpRequest
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_page import StatePage
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.state.state_value import StateValue
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_series_turn import FEED_EVENTS, SeriesTestRig
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_state_store import MemoryStateStore
from tests.integration.acceptance_stores import AcceptanceStores
from tests.integration.aws_acceptance import isolated_stores

TARGET = AdmissionTarget("issuer-test", FiscalEnvironment.CERTIFICATION)
OTHER_ISSUER = AdmissionTarget("other-issuer", TARGET.environment)
OTHER_ENV = AdmissionTarget(TARGET.issuer_id, FiscalEnvironment.PRODUCTION)
HEAD = StateKey("FEED#CERTIFICATION#issuer-test", "HEAD")
START = datetime(2026, 12, 10, tzinfo=UTC)


@pytest.fixture
def store() -> MemoryStateStore:
    return MemoryStateStore()


@pytest.fixture
def clock() -> MemoryClock:
    return MemoryClock(START)


@pytest.fixture
def feed(store: MemoryStateStore, clock: MemoryClock) -> ChangeFeed:
    return ChangeFeed(store, clock, bytes(range(32)))


def _write(store: StateStore, number: int, count: int, *, at: datetime = START) -> None:
    document = DocumentProgress(TARGET, f"test-doc-{number:03}", 1)
    store.transact(append_feed(store, document, FiscalStatus.ACCEPTED, at))
    if count > 1:
        _write(store, number + 1, count - 1, at=at)


def _read(feed: ChangeFeed, size: int, cursor: str | None = None) -> Iterator[int]:
    page = feed.changes(TARGET, cursor, size)
    yield from (event.sequence for event in page.entries)
    if page.entries:
        yield from _read(feed, size, page.cursor)


@pytest.mark.arch("§6.1")
@pytest.mark.arch("P-11")
@pytest.mark.parametrize("start", [0, 9, 10, 99, 100])
@pytest.mark.parametrize("size", [1, 3, 4, 7])
def test_p11_returns_exact_suffix_at_digit_boundaries(
    store: MemoryStateStore, feed: ChangeFeed, start: int, size: int
) -> None:
    _write(store, 1, 105)
    _assert_exact_suffix(feed, start, size)


@pytest.mark.integration
@pytest.mark.arch("P-11(a)")
def test_dev_feed_returns_exact_suffix_for_all_boundary_cursors(dev_aws_session: Session) -> None:
    with isolated_stores(dev_aws_session) as stores:
        _write(stores.state, 1, 105)
        feed = _feed(stores.state)
        tuple(
            map(
                lambda window: _assert_exact_suffix(feed, *window),
                product((0, 9, 10, 99, 100), (1, 3, 4, 7)),
            )
        )


def _assert_exact_suffix(feed: ChangeFeed, start: int, size: int) -> None:
    cursor = feed.changes(TARGET, None, start).cursor if start else None
    assert tuple(_read(feed, size, cursor)) == tuple(range(start + 1, 106))


@pytest.mark.arch("P-11")
def test_p11_requery_after_empty_page_delivers_concurrent_suffix(
    acceptance_stores: AcceptanceStores,
) -> None:
    store = acceptance_stores.state
    feed = _feed(store)
    _write(store, 1, 99)

    def consume(
        previous: tuple[tuple[int, ...], str | None], unused: None
    ) -> tuple[tuple[int, ...], str]:
        events, cursor = previous
        page = feed.changes(TARGET, cursor, 7)
        return (*events, *(event.sequence for event in page.entries)), page.cursor

    initial: tuple[tuple[int, ...], str | None] = ((), None)
    prefix, cursor = reduce(consume, repeat(None, 15), initial)
    empty = feed.changes(TARGET, cursor, 7)
    assert not empty.entries
    _write(store, 100, 6)

    assert prefix == tuple(range(1, 100))
    assert (*prefix, *_read(feed, 7, empty.cursor)) == tuple(range(1, 106))


@pytest.mark.arch("§6.1")
@pytest.mark.parametrize("scope", [OTHER_ISSUER, OTHER_ENV])
def test_cursor_is_bound_to_issuer_and_environment(
    feed: ChangeFeed, scope: AdmissionTarget
) -> None:
    cursor = feed.changes(TARGET, None, 7).cursor
    with pytest.raises(FeedError, match="INVALID_FEED_CURSOR"):
        feed.changes(scope, cursor, 7)


@pytest.mark.arch("§6.1")
def test_changed_cursor_signature_is_rejected(feed: ChangeFeed) -> None:
    cursor = feed.changes(TARGET, None, 7).cursor
    payload, signature = cursor.split(".")
    replacement = "B" if signature.startswith("A") else "A"
    with pytest.raises(FeedError, match="INVALID_FEED_CURSOR"):
        feed.changes(TARGET, f"{payload}.{replacement}{signature[1:]}", 7)


@pytest.mark.arch("§6.1")
@pytest.mark.parametrize("change", [{"feedGeneration": 3}, {"oldestAvailableSeq": 2}])
def test_generation_and_retention_floor_invalidate_old_cursors(
    store: MemoryStateStore, feed: ChangeFeed, change: dict[str, StateValue]
) -> None:
    _write(store, 1, 1)
    cursor = feed.changes(TARGET, None, 2).cursor
    store.transact((StatePatch(HEAD, StateChanges(assign=change)),))
    _write(store, 2, 1)
    old = cursor if "feedGeneration" in change else None
    with pytest.raises(FeedError, match="FEED_RESYNC_REQUIRED"):
        feed.changes(TARGET, old, 2)


@pytest.mark.arch("§6.1")
def test_expired_events_require_snapshot(
    store: MemoryStateStore, feed: ChangeFeed, clock: MemoryClock
) -> None:
    _write(store, 1, 1)
    clock.advance(timedelta(days=30))
    with pytest.raises(FeedError, match="FEED_RESYNC_REQUIRED"):
        feed.changes(TARGET, None, 7)
    assert tuple(entry.document_id for entry in feed.snapshot(TARGET, None, 7).entries) == (
        "test-doc-001",
    )


@pytest.mark.arch("§6.1")
@pytest.mark.parametrize("missing_seq", [2, 3])
def test_feed_refuses_to_skip_a_gap(
    store: MemoryStateStore, feed: ChangeFeed, missing_seq: int
) -> None:
    _write(store, 1, 3)
    missing = StateKey(HEAD.partition_key, f"SEQ#{missing_seq:020}")
    store.transact((StateDelete(missing),))
    with pytest.raises(FeedError, match="FEED_RESYNC_REQUIRED"):
        feed.changes(TARGET, None, 7)


@pytest.mark.arch("§6.1")
def test_snapshot_pages_share_one_cut_and_replay_concurrent_changes(
    store: MemoryStateStore, feed: ChangeFeed
) -> None:
    _write(store, 1, 2)
    first = feed.snapshot(TARGET, None, 1)
    assert first.next_page is not None
    _write(store, 3, 1)
    second = feed.snapshot(TARGET, first.next_page, 7)
    assert second.feed_cursor == first.feed_cursor
    assert first.entries[0].document_id == "test-doc-001"
    assert tuple(entry.document_id for entry in second.entries) == ("test-doc-002", "test-doc-003")
    assert tuple(_read(feed, 7, second.feed_cursor)) == (3,)


@pytest.mark.arch("§6.1")
def test_http_resync_returns_410_and_snapshot_is_issuer_scoped(
    store: MemoryStateStore, feed: ChangeFeed, clock: MemoryClock
) -> None:
    _write(store, 1, 1)
    foreign = DocumentProgress(OTHER_ISSUER, "foreign", 1)
    store.transact(append_feed(store, foreign, FiscalStatus.ACCEPTED, START))
    clock.advance(timedelta(days=30))
    handler = FeedHandler(feed)
    changes = handler.handle(SCOPE, HttpRequest("GET", "/v1/issuers/issuer-test/changes", {}))
    snapshot = handler.handle(SCOPE, HttpRequest("GET", "/v1/issuers/issuer-test/snapshot", {}))
    foreign_response = handler.handle(
        SCOPE, HttpRequest("GET", "/v1/issuers/other-issuer/snapshot", {})
    )

    assert changes.status_code == 410
    assert snapshot.status_code == 200
    assert tuple(entry["documentId"] for entry in json.loads(snapshot.body)["documents"]) == (
        "test-doc-001",
    )
    assert snapshot.headers["Cache-Control"] == "no-store"
    assert foreign_response.status_code == 404


@pytest.mark.arch("§6.1")
def test_snapshot_replays_concurrent_insert_behind_its_page_boundary(
    store: MemoryStateStore, feed: ChangeFeed
) -> None:
    _write(store, 2, 2)
    first = feed.snapshot(TARGET, None, 1)
    assert first.next_page is not None
    _write(store, 1, 1)
    second = feed.snapshot(TARGET, first.next_page, 7)
    replay = feed.changes(TARGET, second.feed_cursor, 7)

    assert first.entries[0].document_id == "test-doc-002"
    assert tuple(entry.document_id for entry in second.entries) == ("test-doc-003",)
    assert tuple(entry.document_id for entry in replay.entries) == ("test-doc-001",)


@pytest.mark.arch("§6.1")
def test_old_feed_without_a_projection_cannot_return_a_partial_snapshot(
    store: MemoryStateStore, feed: ChangeFeed
) -> None:
    store.transact((StatePut(StateItem(HEAD, {"lastSeq": 15})),))
    _write(store, 16, 1)
    with pytest.raises(FeedError, match="FEED_SNAPSHOT_NOT_READY"):
        feed.snapshot(TARGET, None, 7)


@pytest.mark.arch("§6.1")
def test_staged_feed_write_cannot_cross_a_generation_change(
    store: MemoryStateStore, feed: ChangeFeed
) -> None:
    _write(store, 1, 1)
    document = DocumentProgress(TARGET, "second", 1)
    pending = append_feed(store, document, FiscalStatus.ACCEPTED, START)
    store.transact((StatePatch(HEAD, StateChanges(assign={"feedGeneration": 1})),))
    with pytest.raises(PreconditionFailed):
        store.transact(pending)
    assert tuple(_read(feed, 7)) == (1,)


@pytest.mark.arch("§6.1")
def test_retention_also_applies_to_legacy_events_without_ttl(
    store: MemoryStateStore, feed: ChangeFeed, clock: MemoryClock
) -> None:
    _write(store, 1, 1)
    event = StateKey(HEAD.partition_key, "SEQ#00000000000000000001")
    store.transact((StatePatch(event, StateChanges(remove=frozenset({"expiresAt"}))),))
    assert tuple(_read(feed, 7)) == (1,)
    clock.advance(timedelta(days=30))
    with pytest.raises(FeedError, match="FEED_RESYNC_REQUIRED"):
        feed.changes(TARGET, None, 7)


@pytest.mark.arch("§6.1")
@pytest.mark.arch("§7.2")
@pytest.mark.parametrize("predecessor_arrives", [False, True])
def test_snapshot_and_replay_clear_gap_when_document_returns_to_order_hold(
    predecessor_arrives: bool,
) -> None:
    rig = SeriesTestRig()
    document, _intent = rig.active_gap()
    feed = ChangeFeed(rig.state, rig.clock, bytes(range(32)))
    previous = feed.snapshot(TARGET, None, 10)

    if predecessor_arrives:
        predecessor = rig.admit(1042)
        assert rig.start(predecessor) == OutboxEffectOutcome.APPLIED
    else:
        assert rig.resolve(GapResolution.WAIT, "wait-feed").status_code == 202

    snapshot = feed.snapshot(TARGET, None, 10)
    current = next(item for item in snapshot.entries if item.document_id == document)
    replay = feed.changes(TARGET, previous.feed_cursor, 10)
    (changed,) = tuple(item for item in replay.entries if item.document_id == document)
    assert changed == current
    assert current.fiscal_status == FiscalStatus.ORDER_HOLD
    assert current.missing_sequential is None
    if predecessor_arrives:
        assert replay.entries[-2].fiscal_status == FiscalStatus.NUMBER_CLAIMED
        assert changed.sequence == replay.entries[-2].sequence + 1


FEED_PATH = "/v1/issuers/issuer-test"


def _feed(store: StateStore) -> ChangeFeed:
    return ChangeFeed(store, MemoryClock(START), bytes(range(32)))


@pytest.mark.arch("§6.1")
@pytest.mark.arch("§7.2")
def test_grouped_turn_events_leave_head_on_the_last_sequence() -> None:
    rig = SeriesTestRig()
    rig.active_gap()
    predecessor = rig.admit(1042)
    assert rig.start(predecessor) == OutboxEffectOutcome.APPLIED
    events = rig.state.query_strong(FEED_EVENTS, limit=20).items

    assert rig.attributes(HEAD)["lastSeq"] == events[-1].attributes["seq"]
    rig.state.transact(
        append_feed(
            rig.state, DocumentProgress(TARGET, "after-turn", 1), FiscalStatus.ACCEPTED, START
        )
    )
    assert tuple(_read(_feed(rig.state), 7)) == tuple(range(1, len(events) + 2))


@pytest.mark.arch("§6.1")
@pytest.mark.parametrize(
    ("method", "query", "status", "code"),
    [
        ("GET", "/snapshot", 503, "FEED_SNAPSHOT_NOT_READY"),
        ("GET", "/changes?cursor=abc.def", 400, "INVALID_FEED_CURSOR"),
        ("GET", "/changes?limit=0", 400, "INVALID_FEED_REQUEST"),
        ("GET", "/changes?limit=101", 400, "INVALID_FEED_REQUEST"),
        ("GET", "/changes?limit=%2B5", 400, "INVALID_FEED_REQUEST"),
        ("GET", "/changes?cursor=", 400, "INVALID_FEED_REQUEST"),
        ("GET", "/changes?limit=7&page=2", 400, "INVALID_FEED_REQUEST"),
        ("POST", "/changes", 404, "NOT_FOUND"),
    ],
)
def test_feed_http_contract_maps_each_refusal(
    method: str, query: str, status: int, code: str
) -> None:
    store = MemoryStateStore()
    store.transact((StatePut(StateItem(HEAD, {"lastSeq": 15})),))
    _write(store, 16, 1)

    reply = FeedHandler(_feed(store)).handle(SCOPE, HttpRequest(method, FEED_PATH + query, {}))

    assert (reply.status_code, json.loads(reply.body)) == (status, {"code": code})
    assert reply.headers["Cache-Control"] == "no-store"


@pytest.mark.arch("§6.1")
def test_has_more_is_false_on_the_final_page() -> None:
    store = MemoryStateStore()
    _write(store, 1, 3)
    feed = _feed(store)
    first = feed.changes(TARGET, None, 2)
    last = feed.changes(TARGET, first.cursor, 2)

    assert (first.has_more, last.has_more) == (True, False)
    assert tuple(entry.sequence for entry in last.entries) == (3,)


@pytest.mark.arch("§6.1")
def test_first_feed_writers_cannot_both_commit() -> None:
    store = MemoryStateStore()
    winner = append_feed(store, DocumentProgress(TARGET, "winner", 1), FiscalStatus.ACCEPTED, START)
    loser = append_feed(store, DocumentProgress(TARGET, "loser", 1), FiscalStatus.ACCEPTED, START)
    store.transact(winner)

    with pytest.raises(PreconditionFailed):
        store.transact(loser)
    assert tuple(entry.document_id for entry in _feed(store).changes(TARGET, None, 7).entries) == (
        "winner",
    )


@pytest.mark.arch("§6.1")
@pytest.mark.parametrize("read", [ChangeFeed.changes, ChangeFeed.snapshot])
def test_generation_change_during_a_read_requires_resync(
    monkeypatch: pytest.MonkeyPatch,
    read: Callable[[ChangeFeed, AdmissionTarget, str | None, int], object],
) -> None:
    store = MemoryStateStore()
    _write(store, 1, 2)
    query = store.query_strong

    def rebuild_during(key_range: StateRange, *, limit: int, after: str | None = None) -> StatePage:
        store.transact((StatePatch(HEAD, StateChanges(assign={"feedGeneration": 1})),))
        monkeypatch.setattr(store, "query_strong", query)
        return query(key_range, limit=limit, after=after)

    monkeypatch.setattr(store, "query_strong", rebuild_during)
    with pytest.raises(FeedError, match="FEED_RESYNC_REQUIRED"):
        read(_feed(store), TARGET, None, 7)


@pytest.mark.arch("§6.1")
@pytest.mark.arch("§7.2")
def test_repeated_wait_does_not_publish_a_second_order_hold() -> None:
    rig = SeriesTestRig()
    document, _intent = rig.active_gap()
    assert rig.resolve(GapResolution.WAIT, "wait-first").status_code == 202
    second = rig.resolve(GapResolution.WAIT, "wait-second")
    events = rig.state.query_strong(FEED_EVENTS, limit=20).items
    holds = tuple(
        event
        for event in events
        if event.attributes["documentId"] == document
        and event.attributes["fiscalStatus"] == FiscalStatus.ORDER_HOLD
    )

    assert second.status_code == 202
    assert len(holds) == 2
