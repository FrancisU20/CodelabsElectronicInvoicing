from datetime import timedelta

import pytest

from invoicing.application.due_index import epoch_ms
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.domain.batch_row import row_document_id
from tests.acceptance.test_batch_order import _mixed
from tests.acceptance.test_bulk_amplification import PUBLICATION_WINDOW, _publisher
from tests.acceptance.test_invoice_admission import SCOPE
from tests.fakes.bulk_dispatch import LAST

pytestmark = pytest.mark.arch("§7.1 §7.2 §8 P-14")


def test_bulk_recovery_backs_off_only_after_unconsumed_publications() -> None:
    signed, _, batch = _mixed(LAST)
    series = signed.series
    bulk = _publisher(series)
    (key,) = series.intents(row_document_id(batch.message.resource_id, 2))
    outbox = series.outbox
    assert outbox.publish_pending(key, SCOPE.environment)

    def expire(multiplier: int) -> None:
        tick = timedelta(milliseconds=1)
        series.clock.advance(PUBLICATION_WINDOW * multiplier - tick)
        assert not outbox.reconcile(key, SCOPE.environment)
        series.clock.advance(tick)
        assert outbox.reconcile(key, SCOPE.environment)
        assert not outbox.reconcile(key, SCOPE.environment)

    tuple(map(expire, (1, 2, 4, 8, 8)))
    assert bulk.messages() == (bulk.messages()[0],) * 6
    delay = timedelta(seconds=2)
    due = epoch_ms(series.clock.now() + delay)
    assert (
        outbox.apply_effect(key, SCOPE.environment, 1, lambda intent: OutboxEffect(retry_at=due))
        == OutboxEffectOutcome.RETRY
    )
    assert bulk.delays()[-1] == 2
    prior = bulk.messages()
    assert (
        outbox.apply_effect(key, SCOPE.environment, 1, lambda intent: OutboxEffect(retry_at=due))
        == OutboxEffectOutcome.RETRY
    )
    assert bulk.messages() == prior
    series.clock.advance(delay)
    expire(1)
    assert outbox.complete_effect(key, SCOPE.environment, 1, ()) == OutboxEffectOutcome.APPLIED
    assert outbox.complete_effect(key, SCOPE.environment, 1, ()) == OutboxEffectOutcome.ALREADY_DONE
