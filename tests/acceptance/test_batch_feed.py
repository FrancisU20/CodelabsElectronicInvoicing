import json
from datetime import timedelta

import pytest

from invoicing.application.batches.batch_counters import counts
from invoicing.application.feed.change_feed import ChangeFeed
from invoicing.application.feed.feed_error import FeedError
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_key import StateKey
from tests.acceptance.test_batch_rows import materialize
from tests.acceptance.test_invoice_admission import FEED_HEAD, SCOPE
from tests.acceptance.test_series_turn import CUT, SERIES, SeriesTestRig
from tests.fakes.import_rig import ImportRig
from tests.integration.acceptance_stores import AcceptanceStores

pytestmark = pytest.mark.arch("P-08 §6 §6.1 §7.1 §7.2")


def _conflict() -> tuple[ImportRig, SeriesTestRig, str]:
    batch = ImportRig()
    series = SeriesTestRig(AcceptanceStores(batch.store, batch.objects))
    series.initializer.execute(SERIES, CUT)
    owner = series.admit(1042)
    assert series.start(owner) == OutboxEffectOutcome.APPLIED
    materialize(batch)
    document = row_document_id(batch.batch_id, 1)
    (intent,) = series.intents(document)
    publisher = OutboxPublisher(
        batch.store,
        series.queue,
        series.clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=batch.observer,
        bulk_queue=series.queue,
    )
    assert publisher.publish_pending(intent, SCOPE.environment)
    assert series.process(intent) == OutboxEffectOutcome.APPLIED
    return batch, series, document


def test_p08_batch_number_conflict_is_visible_after_acceptance() -> None:
    batch, series, document = _conflict()
    answer = series.invoice.get(SCOPE, document)
    assert answer.status_code == 200
    assert json.loads(answer.body) == {
        "id": document,
        "fiscalStatus": FiscalStatus.CONFLICT,
        "errorCode": SeriesErrorCode.ALREADY_CLAIMED,
    }
    assert counts(batch.store, batch.batch_id) == {"ACCEPTED": 1, "CONFLICT": 1}
    row = series.attributes(StateKey(f"BATCH#{batch.batch_id}", "ITEM#00001"))
    assert row["rowState"] == FiscalStatus.CONFLICT
    assert row["errorCode"] == SeriesErrorCode.ALREADY_CLAIMED
    feed = ChangeFeed(batch.store, batch.clock, bytes(range(32)))
    page = feed.changes(SCOPE.target, None, 10)
    assert [entry.sequence for entry in page.entries] == [1, 2, 3, 4, 5]
    assert all(entry.document_id != batch.batch_id for entry in page.entries)
    accepted, conflict = (entry for entry in page.entries if entry.document_id == document)
    assert accepted.fiscal_status == FiscalStatus.ACCEPTED and "errorCode" not in accepted.fields()
    assert conflict.fiscal_status == FiscalStatus.CONFLICT
    assert conflict.fields()["errorCode"] == SeriesErrorCode.ALREADY_CLAIMED


def test_p08_resync_preserves_the_conflict_code_after_a_feed_gap() -> None:
    batch, _, document = _conflict()
    feed = ChangeFeed(batch.store, batch.clock, bytes(range(32)))
    missing = StateKey(FEED_HEAD.partition_key, "SEQ#00000000000000000003")
    batch.store.transact((StateDelete(missing),))
    with pytest.raises(FeedError, match="FEED_RESYNC_REQUIRED"):
        feed.changes(SCOPE.target, None, 10)
    snapshot = feed.snapshot(SCOPE.target, None, 10)
    (conflict,) = (entry for entry in snapshot.entries if entry.document_id == document)
    assert conflict.fiscal_status == FiscalStatus.CONFLICT
    assert conflict.fields()["errorCode"] == SeriesErrorCode.ALREADY_CLAIMED
    assert not feed.changes(SCOPE.target, snapshot.feed_cursor, 10).entries
