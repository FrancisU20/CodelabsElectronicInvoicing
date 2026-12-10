from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed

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
