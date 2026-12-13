from dataclasses import dataclass

from invoicing.application.feed.feed_entry import FeedEntry


@dataclass(frozen=True, slots=True)
class FeedSnapshot:
    entries: tuple[FeedEntry, ...]
    feed_cursor: str
    next_page: str | None
