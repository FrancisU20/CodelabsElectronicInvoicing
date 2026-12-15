from unittest.mock import Mock

import pytest

from invoicing.composition.outbox import _observe
from invoicing.domain.hashing.canonical_json import JsonValue


@pytest.mark.arch("§8")
def test_bulk_progress_excludes_checkout_and_unchanged_receipts() -> None:
    runtime = Mock()
    receipt: dict[str, JsonValue] = {"fiscalStatus": {"S": "SRI_RECEIVED"}}
    row: dict[str, JsonValue] = {**receipt, "batchId": {"S": "synthetic"}}
    _observe(runtime, {"dynamodb": {"NewImage": receipt}})
    _observe(runtime, {"dynamodb": {"NewImage": row, "OldImage": row}})
    _observe(runtime, {"dynamodb": {"NewImage": {**row, "fiscalStatus": {"S": "ORDER_HOLD"}}}})
    runtime.observer.increment.assert_not_called()
    _observe(runtime, {"dynamodb": {"NewImage": row}})
    runtime.observer.increment.assert_called_once_with("BulkFiscalProgress")
