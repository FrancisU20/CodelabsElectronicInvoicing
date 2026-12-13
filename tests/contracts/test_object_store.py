from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.write_conflict import WriteConflict

pytestmark = [pytest.mark.arch("§7.2"), pytest.mark.arch("§7.3")]


def test_put_if_absent_reads_committed_version_without_overwrite(object_store: ObjectStore) -> None:
    key = "claim/certification/demo/0001"
    winner = object_store.put_if_absent(key, b"first")
    other = object_store.put_if_absent("claim/certification/demo/0002", b"other")
    with pytest.raises(PreconditionFailed):
        object_store.put_if_absent(key, b"second")

    stored = object_store.get(key)
    assert stored is not None
    assert (stored.reference, stored.content) == (winner, b"first")
    assert object_store.get(key, version_id=winner.version_id) == stored
    assert object_store.get(key, version_id=other.version_id) is None


def test_put_if_absent_competing_claimants_have_single_winner(object_store: ObjectStore) -> None:
    key = "claim/certification/demo/concurrent"
    ready = Barrier(2, timeout=10)

    def claim(content: bytes) -> bytes | None:
        ready.wait()
        try:
            object_store.put_if_absent(key, content)
        except PreconditionFailed:
            return None
        return content

    with ThreadPoolExecutor(max_workers=2) as executor:
        winners = tuple(filter(None, executor.map(claim, (b"first", b"second"))))

    stored = object_store.get(key)
    assert stored is not None
    assert winners == (stored.content,)


@pytest.mark.arch("§4.1")
def test_set_tags_preserves_immutable_object_version(object_store: ObjectStore) -> None:
    reference = object_store.put_if_absent(
        "admissions/CERTIFICATION/test/anchor.json", b"anchor", tags={"confirmed": "false"}
    )
    original = object_store.get(reference.key)
    assert original is not None and original.tags == {"confirmed": "false"}

    object_store.set_tags(reference, {"confirmed": "true"})

    updated = object_store.get(reference.key, version_id=reference.version_id)
    assert updated is not None and updated.tags == {"confirmed": "true"}
    assert (updated.reference, updated.content) == (reference, original.content)


def test_put_if_absent_write_conflict_stores_nothing_and_retry_succeeds(
    object_store_conflicts: tuple[ObjectStore, Callable[[int], None]],
) -> None:
    store, arm = object_store_conflicts
    key = "claim/certification/demo/retry"
    arm(1)

    with pytest.raises(WriteConflict):
        store.put_if_absent(key, b"claim")

    assert store.get(key) is None
    reference = store.put_if_absent(key, b"claim")
    stored = store.get(key, version_id=reference.version_id)
    assert stored is not None
    assert (stored.reference, stored.content) == (reference, b"claim")

    arm(1)
    with pytest.raises(WriteConflict):
        store.put_if_absent(key, b"other")
    assert store.get(key) == stored


@pytest.mark.arch("§10.4")
def test_prefix_pages_only_return_matching_immutable_references(object_store: ObjectStore) -> None:
    store = object_store
    first = store.put_if_absent("suppressions/gen-1/first", b"fixture-first")
    second = store.put_if_absent("suppressions/gen-1/second", b"fixture-second")
    store.put_if_absent("suppressions/gen-12/first", b"fixture-other")
    page = store.list_prefix("suppressions/gen-1/", limit=1)
    tail = store.list_prefix("suppressions/gen-1/", limit=1, cursor=page.next_cursor)
    assert page.objects == (first,)
    assert tail.objects == (second,)
    assert tail.next_cursor is None
