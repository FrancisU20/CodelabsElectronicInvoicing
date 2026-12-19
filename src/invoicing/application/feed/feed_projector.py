from datetime import timedelta
from itertools import takewhile
from secrets import token_hex

from invoicing.application.due_index import epoch_ms
from invoicing.application.feed.feed_keys import feed_head
from invoicing.application.feed.feed_publication import publication
from invoicing.application.feed.pending_feed import ABSENT, GROUP, pending_target
from invoicing.application.feed.pending_group import PendingGroup
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict

LEASE = "WRITER"
LEASE_DURATION = timedelta(seconds=15)
TOKEN_BYTES = 16
MAX_ACTIONS = 100
HEAD_AND_LEASE = 2
SINGLE_GROUP_COST = 3
MAX_GROUPS = (MAX_ACTIONS - HEAD_AND_LEASE) // SINGLE_GROUP_COST


class FeedProjector:
    def __init__(self, store: StateStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    def project(self, key: StateKey, environment: FiscalEnvironment) -> int:
        target = pending_target(key, environment)
        if not self._store.deferred_feed or target is None or self._store.get_strong(key) is None:
            return 0
        owner = token_hex(TOKEN_BYTES)
        writer = StateKey(key.partition_key, LEASE)
        now = self._clock.now()
        deadline = epoch_ms(now + LEASE_DURATION)
        lease = StateItem(writer, {"owner": owner, "deadline": deadline})
        expired = StateCondition(less_than={"deadline": epoch_ms(now)})
        try:
            self._store.transact((StatePut(lease, (ABSENT, expired)),))
            release = StateDelete(
                writer, (StateCondition(equal={"owner": owner, "deadline": deadline}),)
            )
            return self._commit(feed_head(target), release, deadline)
        except (PreconditionFailed, WriteConflict):
            return 0

    def _commit(self, head: StateKey, release: StateDelete, deadline: int) -> int:
        current = self._store.get_strong(head)
        groups = self._batch(release.key.partition_key)
        events = tuple(event for group in groups for event in group.events)
        now = self._clock.now()
        if epoch_ms(now) >= deadline:
            return 0
        writes = publication(head, current, events, now) if events else ()
        self._store.transact((release, *writes, *(group.consume() for group in groups)))
        return len(events)

    def _batch(self, partition: str) -> list[PendingGroup]:
        page = self._store.query_strong(StateRange(partition, GROUP, GROUP + "~"), limit=MAX_GROUPS)
        consumed: set[str] = set()
        remaining = MAX_ACTIONS - HEAD_AND_LEASE

        def include(group: PendingGroup) -> bool:
            nonlocal remaining
            cost = 1 + 2 * len(group.events)
            if cost > remaining:
                return False
            if any(
                self._store.get_strong(StateKey(partition, link)) is not None
                for link in set(group.predecessors) - consumed
            ):
                return False
            remaining -= cost
            consumed.add(group.key.sort_key)
            return True

        return list(takewhile(include, map(PendingGroup.read, page.items)))
