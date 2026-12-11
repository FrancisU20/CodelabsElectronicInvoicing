from dataclasses import dataclass

from invoicing.application.feed.feed_error import UNAVAILABLE, FeedError
from invoicing.application.feed.feed_keys import INITIAL_FEED_GENERATION
from invoicing.domain.feed_sequence import FEED_SEQUENCE_MAX
from invoicing.ports.state.state_item import StateItem


@dataclass(frozen=True, slots=True)
class FeedHead:
    last: int
    generation: int
    oldest: int
    snapshot_ready: bool

    @classmethod
    def read(cls, item: StateItem | None) -> "FeedHead":
        if item is None:
            return cls(0, INITIAL_FEED_GENERATION, 1, True)
        last = item.attributes.get("lastSeq")
        generation = item.attributes.get("feedGeneration", INITIAL_FEED_GENERATION)
        oldest = item.attributes.get("oldestAvailableSeq", 1)
        ready = item.attributes.get("snapshotReady", last == 0)
        if (
            type(last) is not int
            or type(generation) is not int
            or type(oldest) is not int
            or not isinstance(ready, bool)
            or not 0 <= last <= FEED_SEQUENCE_MAX
            or not 1 <= oldest <= last + 1
            or generation < 0
        ):
            raise FeedError(UNAVAILABLE)
        return cls(last, generation, oldest, ready)
