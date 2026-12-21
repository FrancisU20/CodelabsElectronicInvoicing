from hashlib import sha256
from unittest.mock import Mock

import pytest

from invoicing.adapters.dynamodb.dynamo_state_store import DynamoStateStore
from invoicing.ports.state.bulk_recovery_groups import BulkRecoveryGroups
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut

pytestmark = pytest.mark.arch("§8 §11")
ISSUER = "issuer-one"
GROUPS = BulkRecoveryGroups((sha256(ISSUER.encode()).hexdigest(), None, None, None))
SOURCE = "invoicing-production"
RESTORED = SOURCE + "-restore-" + "a" * 32


def test_pilot_recovery_preserves_group_and_fences_the_previous_writer() -> None:
    client = Mock()
    previous = DynamoStateStore.recovery(client, SOURCE, lambda: False, bulk_groups=GROUPS)
    current = DynamoStateStore.recovery(client, RESTORED, lambda: True, bulk_groups=GROUPS)
    batch = StateItem(
        StateKey("BATCH#example", "HEADER"),
        {"issuerId": ISSUER, "dueShard": "DUE#PRODUCTION#01", "dueAt": 1},
    )
    with pytest.raises(PermissionError, match="Inactive recovery writer"):
        previous.transact((StatePut(batch),))
    current.transact((StatePut(batch),))
    client.transact_write_items.assert_called_once()
    write = client.transact_write_items.call_args.kwargs["TransactItems"][0]["Put"]
    assert write["TableName"] == RESTORED
    assert write["Item"]["dueShard"] == {"S": "DUE#PRODUCTION#B04"}


@pytest.mark.parametrize("table", ["invoicing-certification", SOURCE + "-restore-invalid"])
def test_pilot_recovery_rejects_unrelated_tables(table: str) -> None:
    with pytest.raises(ValueError, match="Recovery groups require"):
        DynamoStateStore.recovery(Mock(), table, lambda: True, bulk_groups=GROUPS)
