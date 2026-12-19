from dataclasses import replace
from unittest.mock import Mock
from uuid import UUID

import pytest
from botocore.exceptions import ClientError

from invoicing.adapters.dynamodb.dynamo_state_store import DynamoStateStore
from invoicing.adapters.dynamodb.rehearsal_writer import CONTROL, RehearsalWriter
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.fakes.memory_state_store import MemoryStateStore

pytestmark = pytest.mark.arch("§7.1 §7.4")
RUN = UUID(int=1)
WRITER = RehearsalWriter(f"synthetic-restore-{RUN.hex}", "a" * 64, RUN, 7)
CHANGE = StatePut(StateItem(StateKey("DOC#test", "HEADER"), {"revision": 1}))


def _control(generation: int) -> StatePut:
    return StatePut(
        StateItem(
            CONTROL,
            {
                "workerGeneration": generation,
                "enabled": True,
                "tableIdentity": WRITER.identity,
                "runId": RUN.hex,
            },
        )
    )


def test_generation_rotation_blocks_a_prepared_write_atomically() -> None:
    store = MemoryStateStore()
    store.transact((_control(7),))
    prepared = WRITER.protect((CHANGE,))
    store.transact((_control(8),))
    before = store.snapshot()
    with pytest.raises(PreconditionFailed):
        store.transact(prepared)
    assert store.snapshot() == before
    store.transact(replace(WRITER, generation=8).protect((CHANGE,)))
    assert store.get_strong(CHANGE.key) == CHANGE.state_item


@pytest.mark.parametrize(
    "field,value",
    [("enabled", False), ("tableIdentity", "b" * 64), ("runId", UUID(int=2).hex)],
)
def test_rehearsal_requires_matching_enabled_control(field: str, value: str | bool) -> None:
    store = MemoryStateStore()
    with pytest.raises(PreconditionFailed):
        store.transact(WRITER.protect((CHANGE,)))
    control = _control(7)
    control.state_item.attributes[field] = value
    store.transact((control,))
    with pytest.raises(PreconditionFailed):
        store.transact(WRITER.protect((CHANGE,)))


def test_rehearsal_reserves_one_atomic_action_and_protects_control() -> None:
    client = Mock()
    store = DynamoStateStore(client, WRITER)
    changes = tuple(
        StatePut(StateItem(StateKey("DOC#test", str(index)), {})) for index in range(100)
    )
    with pytest.raises(ValueError):
        store.transact(changes)
    with pytest.raises(ValueError):
        store.transact((_control(8),))
    client.transact_write_items.assert_not_called()
    store.transact(changes[:-1])
    client.transact_write_items.assert_called_once()
    actions = client.transact_write_items.call_args.kwargs["TransactItems"]
    assert len(actions) == 100
    check = actions[-1]["ConditionCheck"]
    assert check["TableName"] == WRITER.table
    assert check["Key"] == {"PK": {"S": CONTROL.partition_key}, "SK": {"S": CONTROL.sort_key}}
    assert set(check["ExpressionAttributeNames"].values()) == set(_control(7).state_item.attributes)


@pytest.mark.parametrize(
    "codes,expected",
    [
        ((), RuntimeError),
        (("None", "ConditionalCheckFailed"), RuntimeError),
        (("ConditionalCheckFailed", "None"), PreconditionFailed),
    ],
)
def test_writer_rejection_is_not_a_business_retry(
    codes: tuple[str, ...], expected: type[Exception]
) -> None:
    client = Mock()
    client.exceptions.TransactionCanceledException = ClientError
    client.transact_write_items.side_effect = ClientError(
        {
            "Error": {"Code": "TransactionCanceledException"},
            "CancellationReasons": [{"Code": code} for code in codes],
        },
        "TransactWriteItems",
    )
    with pytest.raises(expected):
        DynamoStateStore(client, WRITER).transact((CHANGE,))
