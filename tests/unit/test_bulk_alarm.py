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


@pytest.mark.arch("§10.4 §11")
@pytest.mark.parametrize("status", ["RETURNED", "NOT_AUTHORIZED"])
def test_rejected_invoice_is_reported_once_and_not_when_corrected(status: str) -> None:
    runtime = Mock()
    rejected: dict[str, JsonValue] = {"fiscalStatus": {"S": status}}
    header: dict[str, JsonValue] = {"Keys": {"SK": {"S": "HEADER"}}, "NewImage": rejected}
    feed: dict[str, JsonValue] = {"Keys": {"SK": {"S": "SEQ#1"}}, "NewImage": rejected}
    _observe(runtime, {"dynamodb": feed})
    _observe(runtime, {"dynamodb": {**header, "OldImage": rejected}})
    runtime.observer.increment.assert_not_called()
    _observe(runtime, {"dynamodb": header})
    runtime.observer.increment.assert_called_once_with(status)
