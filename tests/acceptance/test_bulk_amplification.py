import json
from datetime import timedelta

import pytest

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.application.series.series_turns import ORDER_HOLD_MAX
from invoicing.composition.outbox import CLAIM_SECONDS, PUBLICATION_SECONDS
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_key import StateKey
from tests.acceptance.test_batch_order import RECEIVED, _mixed
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_series_turn import SERIES, SeriesTestRig
from tests.fakes.bulk_dispatch import LAST, advance_bulk
from tests.fakes.memory_queue import MemoryQueue
from tests.fakes.soap_receiver import reception_sequence

pytestmark = pytest.mark.arch("§7.1 §7.2 §8 §17 P-14")
FIRST_NUMBER = 1042
PUBLICATION_WINDOW = timedelta(seconds=PUBLICATION_SECONDS)


def _successor(offset: int) -> str:
    return json.dumps(
        {
            **json.loads(LAST),
            "externalId": f"held-{offset}",
            "secuencial": f"{FIRST_NUMBER + offset:09d}",
        }
    )


def _publisher(series: SeriesTestRig) -> MemoryQueue:
    bulk = MemoryQueue()
    series.outbox = OutboxPublisher(
        series.state,
        series.queue,
        series.clock,
        OutboxTiming(timedelta(seconds=CLAIM_SECONDS), PUBLICATION_WINDOW),
        observer=series.observer,
        bulk_queue=bulk,
        authorization_queue=MemoryQueue(),
    )
    return bulk


def _publish(series: SeriesTestRig, document: str) -> StateKey:
    (initial,) = series.intents(document)
    assert series.outbox.publish_pending(initial, SCOPE.environment)
    return initial


def _hold(series: SeriesTestRig, key: StateKey, document: str) -> None:
    assert series.process(key) in {OutboxEffectOutcome.RETRY, OutboxEffectOutcome.APPLIED}
    assert (
        series.attributes(document_header_key(document))["fiscalStatus"] == FiscalStatus.ORDER_HOLD
    )


def _check_recovery(series: SeriesTestRig, keys: tuple[StateKey, ...]) -> None:
    tick = timedelta(milliseconds=1)
    series.clock.advance(PUBLICATION_WINDOW - tick)
    assert not any(series.outbox.reconcile(key, SCOPE.environment) for key in keys)
    series.clock.advance(tick)
    assert all(series.outbox.reconcile(key, SCOPE.environment) for key in keys)
    assert not any(series.outbox.reconcile(key, SCOPE.environment) for key in keys)


@pytest.mark.parametrize("waiting", [1, 8, 32])
def test_bulk_wait_republishes_without_advancing_the_series(waiting: int) -> None:
    offsets = range(1, waiting + 1)
    rig, _, batch = _mixed(LAST, *map(_successor, offsets))
    series = rig.series
    bulk = _publisher(series)
    receiver = reception_sequence(rig, RECEIVED)
    identifier = batch.message.resource_id
    head = row_document_id(identifier, 2)
    documents = tuple(row_document_id(identifier, offset + 2) for offset in offsets)
    keys = tuple(_publish(series, document) for document in documents)
    initial = bulk.messages()
    assert len(initial) == waiting
    _check_recovery(series, keys)
    assert bulk.messages() == initial * 2
    tuple(map(lambda pair: _hold(series, *pair), zip(keys, documents, strict=True)))
    delays = bulk.delays()[2 * waiting :]
    assert len(delays) <= waiting
    assert all(delay == ORDER_HOLD_MAX.total_seconds() for delay in delays)
    print(f"initial={waiting} expired={waiting} deferred={len(delays)}")
    assert series.attributes(SERIES.counter)["nextToDispatch"] == FIRST_NUMBER
    receiver.receive.assert_not_called()
    tuple(map(lambda stage: advance_bulk(rig, head), range(3)))
    receiver.receive.assert_called_once()
    assert series.attributes(SERIES.counter)["nextToDispatch"] == FIRST_NUMBER + 1
    advance_bulk(rig, documents[0])
    assert series.attributes(SERIES.counter)["inFlightSeq"] == FIRST_NUMBER + 1
    assert not series.queue.messages()
