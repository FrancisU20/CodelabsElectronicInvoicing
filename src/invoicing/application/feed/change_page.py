from dataclasses import dataclass

from invoicing.application.feed.feed_entry import FeedEntry


@dataclass(frozen=True, slots=True)
class ChangePage:
    entries: tuple[FeedEntry, ...]
    cursor: str
    has_more: bool
