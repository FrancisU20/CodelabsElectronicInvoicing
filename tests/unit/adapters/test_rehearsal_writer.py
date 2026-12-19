from dataclasses import replace
from unittest.mock import Mock, patch
from uuid import UUID

import pytest
from botocore.exceptions import ClientError

from invoicing.adapters.dynamodb.dynamo_state_store import DynamoStateStore
from invoicing.adapters.dynamodb.rehearsal_writer import CONTROL, RehearsalWriter
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.composition.mail import _template_catalog
from invoicing.composition.runtime import Runtime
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


def _settings() -> dict[str, str]:
    account = "1" * 12
    return {
        "DEPLOYMENT_ACCOUNT": account,
        "AWS_REGION": "us-east-1",
        "AWS_LAMBDA_FUNCTION_NAME": "invoicing-rehearsal-mail",
        "DEPLOYMENT_ENVIRONMENT": "dev",
        "FISCAL_ENVIRONMENT": "CERTIFICATION",
        "STATE_TABLE": f"invoicing-rehearsal-restore-{RUN.hex}",
        "JOURNAL_BUCKET": f"invoicing-rehearsal-journal-{account}-us-east-1",
        "FISCAL_BUCKET": f"invoicing-rehearsal-fiscal-{account}-us-east-1",
        "DEFERRED_FEED": "enabled",
        "REHEARSAL_IDENTITY": WRITER.identity,
        "REHEARSAL_RUN": RUN.hex,
        "WORKER_GENERATION": str(WRITER.generation),
    }


@pytest.mark.parametrize("restored", [False, True])
def test_runtime_guards_business_and_catalog_writes_on_both_routes(restored: bool) -> None:
    settings = _settings()
    if restored:
        settings["REHEARSAL_RUN"] = UUID(int=2).hex
        settings["STATE_TABLE"] += "-restore-" + settings["REHEARSAL_RUN"]
    with patch("invoicing.composition.runtime.Session") as session:
        runtime = Runtime(settings)
        runtime.store.transact((CHANGE,))
        _template_catalog(runtime).ensure_owner(
            TemplateScope(runtime.environment, "issuer"), "tenant"
        )
    calls = session.return_value.client.return_value.transact_write_items.call_args_list
    assert len(calls) == 2
    assert runtime.dev and runtime.store.deferred_feed
    assert all(
        call.kwargs["TransactItems"][-1]["ConditionCheck"]["TableName"] == settings["STATE_TABLE"]
        for call in calls
    )


@pytest.mark.parametrize(
    "name,value",
    [
        ("DEPLOYMENT_ENVIRONMENT", "certification"),
        ("FISCAL_ENVIRONMENT", "PRODUCTION"),
        ("AWS_LAMBDA_FUNCTION_NAME", "invoicing-dev-mail"),
        ("STATE_TABLE", "invoicing-dev"),
        ("REHEARSAL_IDENTITY", ""),
        ("REHEARSAL_RUN", UUID(int=2).hex),
        ("WORKER_GENERATION", ""),
        ("DEFERRED_FEED", "disabled"),
        ("JOURNAL_BUCKET", "invoicing-rehearsal-journal-foreign"),
        ("STAGING_BUCKET", "invoicing-dev-staging-synthetic"),
        ("DEV_SES_PROFILE", "enabled"),
        ("BREVO_API_KEY", "synthetic"),
        ("EMAIL_SIMULATOR_ARN", "shared"),
        ("SRI_SIMULATOR_URL", "shared"),
    ],
)
def test_runtime_blocks_mixed_rehearsal_before_client_creation(name: str, value: str) -> None:
    with patch("invoicing.composition.runtime.Session") as session, pytest.raises(ValueError):
        Runtime({**_settings(), name: value})
    session.return_value.client.assert_not_called()


def test_runtime_keeps_ordinary_dev_unbound() -> None:
    with patch("invoicing.composition.runtime.Session") as session:
        runtime = Runtime(
            {
                "AWS_REGION": "us-east-1",
                "DEPLOYMENT_ENVIRONMENT": "dev",
                "FISCAL_ENVIRONMENT": "CERTIFICATION",
                "STATE_TABLE": "invoicing-dev",
            }
        )
        runtime.store.transact((CHANGE,))
    actions = session.return_value.client.return_value.transact_write_items.call_args.kwargs[
        "TransactItems"
    ]
    assert len(actions) == 1 and actions[0]["Put"]["TableName"] == "invoicing-dev"


@pytest.mark.parametrize("suffix", ["", f"-restore-{UUID(int=2).hex}"])
def test_runtime_rejects_qualified_rehearsal_table_without_worker_settings(suffix: str) -> None:
    settings = {
        "AWS_REGION": "us-east-1",
        "DEPLOYMENT_ENVIRONMENT": "dev",
        "FISCAL_ENVIRONMENT": "CERTIFICATION",
        "STATE_TABLE": f"synthetic:table/invoicing-rehearsal-restore-{RUN.hex}{suffix}",
    }
    with patch("invoicing.composition.runtime.Session") as session, pytest.raises(ValueError):
        Runtime(settings)
    session.return_value.client.assert_not_called()


def test_rehearsal_rejects_copy_with_inherited_source_generation() -> None:
    with pytest.raises(ValueError, match="Invalid rehearsal writer"):
        replace(WRITER, table=f"{WRITER.table}-restore-{RUN.hex}")
