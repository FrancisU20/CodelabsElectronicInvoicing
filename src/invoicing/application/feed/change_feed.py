from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.feed.change_page import ChangePage
from invoicing.application.feed.feed_cursor import FeedCursor
from invoicing.application.feed.feed_entry import FeedEntry
from invoicing.application.feed.feed_error import (
    INVALID_REQUEST,
    RESYNC_REQUIRED,
    SNAPSHOT_NOT_READY,
    FeedError,
)
from invoicing.application.feed.feed_head import FeedHead
from invoicing.application.feed.feed_keys import (
    FEED_RETENTION,
    PAGE_LIMIT,
    SNAPSHOT_PREFIX,
    feed_head,
)
from invoicing.application.feed.feed_position import FeedPosition
from invoicing.application.feed.feed_snapshot import FeedSnapshot
from invoicing.domain.feed_sequence import FEED_SEQUENCE_MAX, encode_feed_sequence
from invoicing.domain.ulid import ULID_ALPHABET
from invoicing.ports.services.clock import Clock
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore

LAST_EVENT_KEY = encode_feed_sequence(FEED_SEQUENCE_MAX)
ULID_TIME_CHARS = 10
ULID_LENGTH = 26
MILLIS_PER_SECOND = 1000
RETENTION_SECONDS = int(FEED_RETENTION.total_seconds())


class ChangeFeed:
    def __init__(self, store: StateStore, clock: Clock, cursor_key: bytes) -> None:
        self._store = store
        self._clock = clock
        self._cursor = FeedCursor(cursor_key)

    def changes(self, target: AdmissionTarget, cursor: str | None, limit: int) -> ChangePage:
        _validate_limit(limit)
        head = self._head(target)
        position = self._position(target, cursor, head, snapshot=False)
        if position.sequence == FEED_SEQUENCE_MAX:
            return ChangePage((), self._cursor.encode(target, position), False)
        first = position.sequence + 1
        page = self._store.query_strong(
            StateRange(
                feed_head(target).partition_key, encode_feed_sequence(first), LAST_EVENT_KEY
            ),
            limit=limit,
        )
        now = int(self._clock.now().timestamp())
        if any(
            item.key.sort_key != encode_feed_sequence(sequence) or _expired(item, now)
            for sequence, item in enumerate(page.items, start=first)
        ):
            raise FeedError(RESYNC_REQUIRED)
        entries = tuple(map(FeedEntry.read, page.items))
        if any(entry.sequence != expected for expected, entry in enumerate(entries, start=first)):
            raise FeedError(RESYNC_REQUIRED)
        latest = entries[-1].sequence if entries else position.sequence
        if page.next_sort_key is None and latest < head.last:
            raise FeedError(RESYNC_REQUIRED)
        self._check_generation(target, head)
        next_position = FeedPosition(head.generation, latest)
        return ChangePage(
            entries, self._cursor.encode(target, next_position), page.next_sort_key is not None
        )

    def snapshot(self, target: AdmissionTarget, cursor: str | None, limit: int) -> FeedSnapshot:
        _validate_limit(limit)
        head = self._head(target)
        if not head.snapshot_ready:
            raise FeedError(SNAPSHOT_NOT_READY)
        position = self._position(target, cursor, head, snapshot=True)
        page = self._store.query_strong(
            StateRange(feed_head(target).partition_key, SNAPSHOT_PREFIX, f"{SNAPSHOT_PREFIX}~"),
            limit=limit,
            after=position.after,
        )
        self._check_generation(target, head)
        next_page = (
            self._cursor.encode(
                target, FeedPosition(head.generation, position.sequence, page.next_sort_key)
            )
            if page.next_sort_key is not None
            else None
        )
        cut = self._cursor.encode(target, FeedPosition(head.generation, position.sequence))
        return FeedSnapshot(tuple(map(FeedEntry.read, page.items)), cut, next_page)

    def _head(self, target: AdmissionTarget) -> FeedHead:
        return FeedHead.read(self._store.get_strong(feed_head(target)))

    def _check_generation(self, target: AdmissionTarget, previous: FeedHead) -> None:
        if self._head(target).generation != previous.generation:
            raise FeedError(RESYNC_REQUIRED)

    def _position(
        self, target: AdmissionTarget, cursor: str | None, head: FeedHead, *, snapshot: bool
    ) -> FeedPosition:
        if cursor is None:
            position = FeedPosition(head.generation, head.last if snapshot else 0)
        else:
            position = self._cursor.decode(target, cursor, snapshot=snapshot)
        if (
            position.generation != head.generation
            or position.sequence < head.oldest - 1
            or position.sequence > head.last
        ):
            raise FeedError(RESYNC_REQUIRED)
        return position


def _expired(item: StateItem, now: int) -> bool:
    expiry = item.attributes.get("expiresAt")
    if expiry is not None:
        return type(expiry) is not int or expiry <= now
    legacy_id = item.attributes.get("eventId")
    if not isinstance(legacy_id, str) or len(legacy_id) != ULID_LENGTH or legacy_id[0] > "7":
        raise FeedError(RESYNC_REQUIRED)
    try:
        timestamp = sum(
            ULID_ALPHABET.index(character) << (5 * offset)
            for offset, character in enumerate(reversed(legacy_id[:ULID_TIME_CHARS]))
        )
    except ValueError:
        raise FeedError(RESYNC_REQUIRED) from None
    return timestamp // MILLIS_PER_SECOND + RETENTION_SECONDS <= now


def _validate_limit(limit: int) -> None:
    if type(limit) is not int or not 1 <= limit <= PAGE_LIMIT:
        raise FeedError(INVALID_REQUEST)
