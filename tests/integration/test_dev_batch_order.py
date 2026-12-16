from os import environ

import pytest

from invoicing.domain.batch_row import row_document_id
from tests.integration.batch_traffic import invoice, receipt, reference, submit, throughput
from tests.integration.dev_batch import DevBatch
from tests.integration.test_dev_pilot import _client, _dev_pilot_url


@pytest.mark.integration
@pytest.mark.arch("§7.2 §7.3 §17 P-14")
def test_dev_measures_mixed_series_with_attempt_evidence() -> None:
    dev = DevBatch.open("P14")
    primary = environ["INVOICING_DEV_BATCH_ESTAB"]
    control = environ["INVOICING_DEV_BATCH_CONTROL"]
    assert primary != control
    first = int(environ["INVOICING_DEV_BATCH_FIRST"])
    cashier = invoice(dev.run, dev.started, primary, first + 1)
    phase = environ["INVOICING_DEV_BATCH_PHASE"]
    if phase == "submit":
        rows = [invoice(dev.run, dev.started, series, first) for series in (primary, control)]
        with _client(_dev_pilot_url()) as client:
            submit(
                dev,
                client,
                "batches",
                {"batchExternalId": dev.run, "documentType": "01", "rows": [*rows]},
            )
            submit(dev, client, "invoices", cashier)
        return
    assert phase == "verify"
    batch = reference(dev, dev.run, batch=True)
    earlier = receipt(dev, row_document_id(batch, 1))
    other = receipt(dev, row_document_id(batch, 2))
    later = receipt(dev, reference(dev, str(cashier["externalId"])))
    assert earlier[0] <= earlier[1] <= later[0] <= later[1]
    assert other[0] <= other[1]
    assert len({earlier[2], other[2], later[2]}) == 3
    start = min(earlier[0], other[0])
    print(
        f"informational primary/s={throughput(start, later[1], 2)} "
        f"control/s={throughput(start, other[1], 1)}"
    )
    print(
        [
            (sent.isoformat(), end.isoformat(), digest[:12])
            for sent, end, digest in (earlier, other, later)
        ]
    )
