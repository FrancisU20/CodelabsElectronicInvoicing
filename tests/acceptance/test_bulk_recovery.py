from unittest.mock import patch

import pytest

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.series.series_turns import ORDER_HOLD_MAX
from invoicing.domain.batch_row import row_document_id
from tests.acceptance.test_batch_order import RECEIVED, _mixed
from tests.acceptance.test_bulk_amplification import (
    FIRST_NUMBER,
    PUBLICATION_WINDOW,
    _publisher,
    _successor,
)
from tests.acceptance.test_invoice_admission import FEED_HEAD, SCOPE
from tests.acceptance.test_series_turn import SERIES
from tests.fakes.bulk_dispatch import LAST, advance_bulk
from tests.fakes.soap_receiver import reception_sequence


@pytest.mark.arch("§7.1 §7.2")
def test_expired_legacy_hold_recovers_once_without_an_extra_feed_event() -> None:
    signed, _, batch = _mixed(LAST, _successor(1), _successor(2))
    series = signed.series
    _publisher(series)
    receiver = reception_sequence(signed, RECEIVED, RECEIVED)
    first, second, last = (
        row_document_id(batch.message.resource_id, index) for index in range(2, 5)
    )
    with patch("invoicing.application.series.series_turns.guarded_hold", return_value=()):
        assert series.start(last) == OutboxEffectOutcome.RETRY
    (intent,) = series.intents(last)
    previous = series.attributes(FEED_HEAD)["lastSeq"]
    series.clock.advance(PUBLICATION_WINDOW + ORDER_HOLD_MAX)
    assert series.outbox.reconcile(intent, SCOPE.environment)
    assert series.process(intent) == OutboxEffectOutcome.APPLIED
    assert series.process(intent) == OutboxEffectOutcome.ALREADY_DONE
    assert series.attributes(document_header_key(last))["delegatedTurn"] is True
    assert series.attributes(FEED_HEAD)["lastSeq"] == previous
    receiver.receive.assert_not_called()
    assert series.start(second) == OutboxEffectOutcome.RETRY
    tuple(map(lambda stage: advance_bulk(signed, first), range(3)))
    series.clock.advance(ORDER_HOLD_MAX)
    tuple(map(lambda stage: advance_bulk(signed, second), range(3)))
    advance_bulk(signed, last)
    assert series.attributes(SERIES.counter)["inFlightSeq"] == FIRST_NUMBER + 2
    assert receiver.receive.call_count == 2
