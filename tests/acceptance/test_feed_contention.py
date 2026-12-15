from datetime import UTC, datetime

import pytest

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.batch_counters import counter, counts
from invoicing.application.document_effects import append_feed
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.feed.feed_keys import feed_head
from invoicing.domain.feed_sequence import encode_feed_sequence
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateOperation
from tests.fakes.memory_state_store import MemoryStateStore

ROWS = 1000
BATCH = "synthetic"
EPOCH = datetime(2026, 12, 1, tzinfo=UTC)
PRIMARY = AdmissionTarget("primary", FiscalEnvironment.CERTIFICATION)
SECONDARY = AdmissionTarget("secondary", FiscalEnvironment.CERTIFICATION)


@pytest.mark.arch("§6.1")
@pytest.mark.parametrize(("peer", "conflicts"), [(PRIMARY, 500), (SECONDARY, 0)])
def test_feed_racing_pairs_have_contiguous_sequences_and_exact_counts(
    peer: AdmissionTarget, conflicts: int
) -> None:
    store = MemoryStateStore()

    def prepare(position: int, target: AdmissionTarget) -> tuple[StateOperation, ...]:
        key = StateKey(f"BATCH#{BATCH}-{position % 2}", f"ITEM#{position:05d}")
        document = DocumentProgress(target, str(position), 1)
        return (
            *append_feed(store, document, FiscalStatus.ACCEPTED, EPOCH),
            counter(key, FiscalStatus.ACCEPTED),
        )

    def race(position: int) -> int:
        first = prepare(position, PRIMARY)
        second = prepare(position + 1, peer)
        store.transact(first)
        try:
            store.transact(second)
            return 0
        except PreconditionFailed:
            store.transact(prepare(position + 1, peer))
            return 1

    assert sum(map(race, range(1, ROWS, 2))) == conflicts
    assert all(
        counts(store, f"{BATCH}-{lane}") == {FiscalStatus.ACCEPTED: ROWS // 2} for lane in (0, 1)
    )
    assert all(_matches(store, peer, position) for position in range(1, ROWS + 1))


def _matches(store: MemoryStateStore, peer: AdmissionTarget, position: int) -> bool:
    target = PRIMARY if position % 2 else peer
    sequence = position if peer == PRIMARY else (position + 1) // 2
    key = StateKey(feed_head(target).partition_key, encode_feed_sequence(sequence))
    event = store.get_strong(key)
    return event is not None and event.attributes["documentId"] == str(position)
