from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from unittest.mock import Mock, patch

import pytest
from mypy_boto3_dynamodb.type_defs import (
    GlobalSecondaryIndexDescriptionTypeDef,
    TableDescriptionTypeDef,
)

from invoicing.adapters.dynamodb.dynamo_table_recovery import DynamoTableRecovery, _identity
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.feed.change_feed import ChangeFeed
from invoicing.application.feed.feed_error import FeedError
from invoicing.application.feed.feed_keys import feed_head
from invoicing.application.feed.pending_feed import GROUP, pending_partition
from invoicing.application.restore.restore_evidence import RestoreEvidence
from invoicing.application.restore.restore_orchestrator import RestoreOrchestrator
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.application.restore.table_restore import TableRestore
from invoicing.composition.dev_celcer import TABLE
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.bulk_recovery_groups import BulkRecoveryGroups
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_restore_orchestrator import APPROVAL, CONTROL, POINT, PROOF, RUN
from tests.acceptance.test_series_turn import SERIES
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_control_params import MemoryControlParams
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_table_recovery import MemoryTableRecovery

pytestmark = pytest.mark.arch("§6.1 §7.1 §7.4")
SOURCE = "frozen"
DESTINATION = RUN.table_name(SOURCE)
ORIGIN: TableDescriptionTypeDef = {"TableName": SOURCE, "TableArn": SOURCE, "TableId": "original"}
TARGET = AdmissionTarget("issuer-test", RUN.environment)
HEAD = feed_head(TARGET)
SNAPSHOT = StateItem(HEAD, {"lastSeq": 0, "feedGeneration": 1})


@pytest.fixture
def coordinator() -> RestoreOrchestrator:
    worker = RestoreOrchestrator(
        RUN,
        MemoryObjectStore(),
        MemoryControlParams(CONTROL),
        MemoryClock(POINT + timedelta(minutes=1)),
    )
    worker.freeze(PROOF, APPROVAL)
    worker.execute(RestoreStep.INVENTORY, lambda: 1)
    return worker


def test_restore_rotates_the_destination_feed_once_without_touching_the_source(
    coordinator: RestoreOrchestrator,
) -> None:
    profile = StateItem(StateKey("ISSUER#second", f"PROFILE#{RUN.environment}"), {})
    tables = MemoryTableRecovery(SOURCE, (SNAPSHOT, profile))
    frozen = StateItem(HEAD, {"lastSeq": 0, "feedGeneration": 2})
    tables.origin.transact((StatePut(frozen),))
    restore = TableRestore(tables, SOURCE, RUN)
    clock = MemoryClock(POINT)
    cursor = ChangeFeed(tables.origin, clock, bytes(range(32))).changes(TARGET, None, 1).cursor
    assert coordinator.restore_table(restore) == 1
    with pytest.raises(ValueError, match="Conflicting"):
        coordinator.restore_table(replace(restore, source="foreign"))
    assert coordinator.validate_table(restore, APPROVAL) == 2
    assert restore.validate() == 2
    assert tables.origin.get_strong(HEAD) == frozen
    updated = tables.restored.get_strong(HEAD)
    assert updated and updated.attributes["feedGeneration"] == 3
    with pytest.raises(FeedError, match="FEED_RESYNC_REQUIRED"):
        ChangeFeed(tables.restored, clock, bytes(range(32))).changes(TARGET, cursor, 1)
    assert coordinator.execute(RestoreStep.ADMISSIONS, lambda: 1) == 1


@pytest.mark.parametrize("sort", ["HEADER", "EXT#order", "BATCHREF#purchase"])
def test_restore_refuses_expiring_business_records(
    coordinator: RestoreOrchestrator, sort: str
) -> None:
    invalid = StateItem(StateKey("DOC#synthetic", sort), {"expiresAt": 10})
    tables = MemoryTableRecovery(SOURCE, (SNAPSHOT, invalid))
    restore = TableRestore(tables, SOURCE, RUN)
    coordinator.restore_table(restore)
    with pytest.raises(ValueError, match="TTL"):
        coordinator.validate_table(restore, APPROVAL)
    assert tables.restored.get_strong(HEAD) == SNAPSHOT
    with pytest.raises(ValueError, match="prerequisites"):
        coordinator.execute(RestoreStep.ADMISSIONS, lambda: 0)


def _index(failure: str) -> GlobalSecondaryIndexDescriptionTypeDef:
    return {
        "IndexName": "GSI_DUE",
        "IndexStatus": "CREATING" if failure == "index" else "ACTIVE",
        "Projection": {"ProjectionType": "KEYS_ONLY"},
        "KeySchema": [
            {"KeyType": "HASH", "AttributeName": "dueShard"},
            {"KeyType": "RANGE", "AttributeName": "dueAt"},
        ],
    }


def _table(failure: str) -> TableDescriptionTypeDef:
    return {
        "TableArn": "destination",
        "TableName": DESTINATION,
        "TableId": "restored",
        "RestoreSummary": {
            "SourceTableArn": SOURCE,
            "RestoreDateTime": POINT,
            "RestoreInProgress": False,
        },
        "TableStatus": "ACTIVE",
        "KeySchema": [
            {"KeyType": "HASH", "AttributeName": "PK"},
            {"KeyType": "RANGE", "AttributeName": "SK"},
        ],
        "AttributeDefinitions": [
            {"AttributeName": "PK", "AttributeType": "S"},
            {"AttributeName": "SK", "AttributeType": "S"},
            {"AttributeName": "dueAt", "AttributeType": "N"},
            {"AttributeName": "dueShard", "AttributeType": "S"},
        ],
        "GlobalSecondaryIndexes": [_index(failure)],
        "LatestStreamArn": "stream",
        "StreamSpecification": {
            "StreamEnabled": failure != "stream",
            "StreamViewType": "NEW_AND_OLD_IMAGES",
        },
    }


def _client(failure: str) -> Mock:
    client = Mock()
    client.get_paginator.return_value.paginate.return_value = [{"Items": []}]
    client.exceptions.TableAlreadyExistsException = FileExistsError
    client.restore_table_to_point_in_time.side_effect = FileExistsError
    client.describe_table.side_effect = [
        {"Table": ORIGIN},
        {"Table": _table(failure)},
        {"Table": _table(failure)},
        {"Table": ORIGIN},
        {"Table": _table(failure)},
        {"Table": ORIGIN},
        {"Table": _table(failure)},
    ]
    client.describe_time_to_live.return_value = {
        "TimeToLiveDescription": {
            "TimeToLiveStatus": "ENABLED",
            "AttributeName": "wrong" if failure == "TTL" else "expiresAt",
        }
    }
    client.describe_continuous_backups.return_value = {
        "ContinuousBackupsDescription": {
            "PointInTimeRecoveryDescription": {
                "RecoveryPeriodInDays": 1 if failure == "PITR" else 35,
                "PointInTimeRecoveryStatus": "ENABLED",
            }
        }
    }
    return client


@pytest.mark.parametrize("failure", ["index", "stream", "IAM", "TTL", "PITR"])
def test_restore_gate_requires_the_complete_destination_inventory(
    coordinator: RestoreOrchestrator, failure: str
) -> None:
    client = _client(failure)
    tables = DynamoTableRecovery(
        client, lambda table, stream: failure != "IAM", coordinator.evidence
    )
    restore = TableRestore(tables, SOURCE, RUN)
    coordinator.restore_table(restore)
    client.restore_table_to_point_in_time.assert_called_once_with(
        SourceTableName=SOURCE, TargetTableName=restore.destination, RestoreDateTime=POINT
    )
    with pytest.raises(ValueError, match=failure):
        coordinator.validate_table(restore, APPROVAL)
    with pytest.raises(ValueError, match="prerequisites"):
        coordinator.execute(RestoreStep.ADMISSIONS, lambda: 0)
    client.transact_write_items.assert_not_called()


def test_restore_requires_the_original_point_when_the_destination_exists() -> None:
    client = _client("")
    tables = DynamoTableRecovery(
        client,
        lambda table, stream: (table, stream) == ("destination", "stream"),
        RestoreEvidence(RUN, MemoryObjectStore()),
    )
    tables.restore(SOURCE, DESTINATION, POINT)
    tables.validate(SOURCE, DESTINATION, POINT)
    with pytest.raises(ValueError, match="PITR"):
        tables.restore(SOURCE, DESTINATION, POINT - timedelta(seconds=1))


def test_restore_rejects_pending_changes_before_rotation() -> None:
    pending = StateItem(StateKey(pending_partition(TARGET), GROUP + "synthetic"), {})
    tables = MemoryTableRecovery(SOURCE, (SNAPSHOT, pending))
    restore = TableRestore(tables, SOURCE, RUN)
    restore.restore()
    with pytest.raises(ValueError, match="isolated projection"):
        restore.validate()
    assert tables.restored.get_strong(HEAD) == SNAPSHOT


def _restart(client: Mock, objects: MemoryObjectStore) -> DynamoTableRecovery:
    return DynamoTableRecovery(client, lambda table, stream: True, RestoreEvidence(RUN, objects))


def _capture(client: Mock, objects: MemoryObjectStore) -> None:
    creating = _table("")
    creating["TableStatus"] = "CREATING"
    creating["RestoreSummary"]["RestoreInProgress"] = True
    client.restore_table_to_point_in_time.side_effect = None
    client.restore_table_to_point_in_time.return_value = {"TableDescription": creating}
    client.describe_table.side_effect = [{"Table": ORIGIN}, {"Table": creating}]
    with pytest.raises(ValueError, match="completed PITR"):
        _restart(client, objects).restore(SOURCE, DESTINATION, POINT)


def test_restore_reuses_creation_proof_after_summary_disappears() -> None:
    objects = MemoryObjectStore()
    client = _client("")
    _capture(client, objects)
    active = _table("")
    del active["RestoreSummary"]
    client.describe_table.side_effect = [{"Table": ORIGIN}, {"Table": active}] * 2
    resumed = _restart(client, objects)
    resumed.restore(SOURCE, DESTINATION, POINT)
    resumed.validate(SOURCE, DESTINATION, POINT)
    client.restore_table_to_point_in_time.assert_called_once()


@pytest.mark.parametrize(
    "failure", ["missing", "replaced", "source", "progress", "point", "identity"]
)
def test_validate_rejects_unproven_or_replaced_destination(failure: str) -> None:
    objects = MemoryObjectStore()
    client = _client("")
    _capture(client, objects)
    active = _table("")
    origin = ORIGIN.copy()
    match failure:
        case "missing":
            objects = MemoryObjectStore()
            del active["RestoreSummary"]
        case "replaced":
            active["TableId"] = "different"
        case "source":
            origin["TableId"] = "changed"
        case "progress":
            active["RestoreSummary"]["RestoreInProgress"] = True
        case "point":
            active["RestoreSummary"]["RestoreDateTime"] = POINT - timedelta(seconds=1)
        case "identity":
            del active["TableId"]
    client.describe_table.side_effect = [{"Table": origin}, {"Table": active}]
    with pytest.raises(ValueError, match="PITR"):
        _restart(client, objects).validate(SOURCE, DESTINATION, POINT)


@pytest.mark.parametrize("failure", ["generation", "environment", "objects"])
def test_restore_rejects_mismatched_evidence_before_creation(
    coordinator: RestoreOrchestrator, failure: str
) -> None:
    record = coordinator.evidence
    match failure:
        case "generation":
            record = replace(record, run=replace(RUN, generation=RUN.generation + 1))
        case "environment":
            record = replace(record, run=replace(RUN, environment=FiscalEnvironment.PRODUCTION))
        case "objects":
            record = replace(record, objects=MemoryObjectStore())
    client = _client("")
    tables = DynamoTableRecovery(client, lambda table, stream: True, record)
    with pytest.raises(ValueError, match="PITR context"):
        coordinator.restore_table(TableRestore(tables, SOURCE, RUN))
    client.restore_table_to_point_in_time.assert_not_called()


def test_completed_restore_rechecks_physical_destination(
    coordinator: RestoreOrchestrator,
) -> None:
    client = _client("")
    tables = DynamoTableRecovery(client, lambda table, stream: True, coordinator.evidence)
    recovery = TableRestore(tables, SOURCE, RUN)
    coordinator.restore_table(recovery)
    with patch.object(TableRestore, "validate", return_value=1):
        coordinator.validate_table(recovery, APPROVAL)
    replaced = _table("")
    replaced["TableId"] = "replacement"
    del replaced["RestoreSummary"]
    client.describe_table.side_effect = [{"Table": ORIGIN}, {"Table": replaced}] * 2
    with pytest.raises(ValueError, match="PITR"):
        coordinator.restore_table(recovery)
    with pytest.raises(ValueError, match="PITR"):
        coordinator.validate_table(recovery, APPROVAL)
    client.restore_table_to_point_in_time.assert_called_once()


def test_recovery_stream_must_match_the_current_table(
    coordinator: RestoreOrchestrator,
) -> None:
    client = Mock()
    client.describe_table.return_value = {"Table": _table("")}
    tables = DynamoTableRecovery(client, lambda table, stream: True, coordinator.evidence)
    destination = RUN.table_name(SOURCE)
    tables.require_stream(destination, "stream")
    with pytest.raises(ValueError, match="stream"):
        tables.require_stream(destination, "source-stream")


@pytest.mark.parametrize("drift", ["ttl", "rotation"])
def test_completed_validation_rechecks_without_repairing_drift(
    coordinator: RestoreOrchestrator, drift: str
) -> None:
    tables = MemoryTableRecovery(SOURCE, (SNAPSHOT,))
    recovery = TableRestore(tables, SOURCE, RUN)
    coordinator.restore_table(recovery)
    coordinator.validate_table(recovery, APPROVAL)
    coordinator.execute(RestoreStep.ADMISSIONS, lambda: 1)
    invalid = StateItem(StateKey("DOC#synthetic", "HEADER"), {"expiresAt": 10})
    tables.restored.transact((StatePut(invalid if drift == "ttl" else SNAPSHOT),))
    before = tables.restored.snapshot()
    with pytest.raises(ValueError, match="TTL|rotation"):
        coordinator.validate_table(recovery, APPROVAL)
    with pytest.raises(ValueError, match="Repeat table validation"):
        coordinator.execute(RestoreStep.ADMISSIONS, lambda: 1)
    with pytest.raises(ValueError, match="Repeat table validation"):
        coordinator.execute(RestoreStep.OWNERS, lambda: 1)
    with pytest.raises(ValueError, match="Repeat table validation"):
        coordinator.execute(RestoreStep.REFERENCES, lambda: 1)
    assert tables.restored.snapshot() == before


def _protected_destination(client: Mock, objects: MemoryObjectStore) -> DynamoTableRecovery:
    tables = DynamoTableRecovery(
        client, lambda table, stream: True, RestoreEvidence(RUN, objects), worker_generation=8
    )
    tables.restore(SOURCE, DESTINATION, POINT)
    return tables


def test_validated_rehearsal_writes_only_to_the_bound_destination() -> None:
    client = _client("")
    objects = MemoryObjectStore()
    recovery = _protected_destination(client, objects)
    with pytest.raises(PermissionError):
        recovery.state(DESTINATION)
    recovery.validate(SOURCE, DESTINATION, POINT)
    with pytest.raises(PermissionError):
        recovery.state(SOURCE).transact((StatePut(SNAPSHOT),))
    with pytest.raises(PermissionError):
        recovery.state("foreign")
    client.transact_write_items.assert_not_called()
    destination = recovery.state(DESTINATION)
    assert destination.transaction_limit == 99 and destination.deferred_feed
    destination.transact((StatePut(SNAPSHOT),))
    write, check = client.transact_write_items.call_args.kwargs["TransactItems"]
    assert write["Put"]["TableName"] == check["ConditionCheck"]["TableName"] == DESTINATION
    condition = check["ConditionCheck"]
    assert {"N": "8"} in condition["ExpressionAttributeValues"].values()
    assert {"S": RUN.run_id.hex} in condition["ExpressionAttributeValues"].values()


@pytest.mark.parametrize("generation", [None, 8])
def test_failed_validation_revokes_existing_rehearsal_writer(generation: int | None) -> None:
    client = _client("")
    recovery = DynamoTableRecovery(
        client,
        lambda table, stream: True,
        RestoreEvidence(RUN, MemoryObjectStore()),
        worker_generation=generation,
    )
    recovery.restore(SOURCE, DESTINATION, POINT)
    recovery.validate(SOURCE, DESTINATION, POINT)
    writer = recovery.state(DESTINATION)
    client.describe_table.side_effect = [{"Table": ORIGIN}, {"Table": _table("")}] * 3
    recovery.validate(SOURCE, RUN.table_name(SOURCE), POINT)
    writer.transact((StatePut(SNAPSHOT),))
    client.describe_time_to_live.return_value = {
        "TimeToLiveDescription": {"TimeToLiveStatus": "DISABLED"}
    }
    with pytest.raises(ValueError, match="TTL"):
        recovery.validate(SOURCE, DESTINATION, POINT)
    with pytest.raises(PermissionError):
        writer.transact((StatePut(SNAPSHOT),))
    client.describe_time_to_live.return_value = _client("").describe_time_to_live.return_value
    recovery.validate(SOURCE, DESTINATION, POINT)
    with pytest.raises(PermissionError):
        writer.transact((StatePut(SNAPSHOT),))
    client.transact_write_items.assert_called_once()


@pytest.mark.parametrize("generation", [None, RUN.generation, 9])
def test_rehearsal_restart_cannot_drop_or_replace_worker_generation(generation: int | None) -> None:
    client = _client("")
    objects = MemoryObjectStore()
    _protected_destination(client, objects)
    changed = DynamoTableRecovery(
        client,
        lambda table, stream: True,
        RestoreEvidence(RUN, objects),
        worker_generation=generation,
    )
    with pytest.raises(ValueError, match="PITR"):
        changed.validate(SOURCE, DESTINATION, POINT)
    with pytest.raises(PermissionError):
        changed.state(DESTINATION)


def test_interrupted_protected_restore_cannot_resume_without_worker_generation() -> None:
    client = _client("")
    objects = MemoryObjectStore()
    client.restore_table_to_point_in_time.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        _protected_destination(client, objects)
    client.restore_table_to_point_in_time.side_effect = FileExistsError
    client.describe_table.side_effect = [{"Table": ORIGIN}]
    with pytest.raises(ValueError, match="Conflicting"):
        _restart(client, objects).restore(SOURCE, DESTINATION, POINT)
    client.restore_table_to_point_in_time.assert_called_once()
    client.transact_write_items.assert_not_called()


@pytest.mark.parametrize("resuming", [False, True])
def test_rejected_inventory_revokes_every_writer_until_fresh_validation(resuming: bool) -> None:
    client = _client("")
    tables = _protected_destination(client, MemoryObjectStore())
    tables.validate(SOURCE, DESTINATION, POINT)
    writer = tables.state(DESTINATION)
    client.describe_table.side_effect = [{"Table": ORIGIN}, {"Table": _table("")}] * 2
    header = {"PK": {"S": "DOC#test"}, "SK": {"S": "HEADER"}, "expiresAt": {"N": "7"}}
    client.get_paginator.return_value.paginate.return_value = [{"Items": [header]}]
    recovery = TableRestore(tables, SOURCE, RUN)
    with pytest.raises(ValueError, match="TTL"):
        if resuming:
            recovery.recheck(1)
        else:
            recovery.validate()
    with pytest.raises(PermissionError):
        writer.transact((StatePut(SNAPSHOT),))
    with pytest.raises(PermissionError):
        tables.state(DESTINATION)
    tables.validate(SOURCE, DESTINATION, POINT)
    with pytest.raises(PermissionError):
        writer.transact((StatePut(SNAPSHOT),))
    client.transact_write_items.assert_not_called()


def test_failed_series_validation_revokes_writers_after_feed_checks(
    coordinator: RestoreOrchestrator,
) -> None:
    tables = MemoryTableRecovery(SOURCE, (SNAPSHOT,))
    recovery = TableRestore(tables, SOURCE, RUN)
    coordinator.restore_table(recovery)
    coordinator.validate_table(recovery, APPROVAL)
    prior = tables.state(DESTINATION)
    counter = StateItem(SERIES.counter, {})
    tables.restored.transact((StatePut(counter),))
    with pytest.raises(ValueError, match="Mismatched recovery series"):
        coordinator.validate_table(recovery, APPROVAL)
    with pytest.raises(PermissionError):
        prior.transact((StatePut(SNAPSHOT),))
    with pytest.raises(PermissionError):
        tables.state(DESTINATION)


def test_failed_approval_revokes_the_rechecked_destination(
    coordinator: RestoreOrchestrator,
) -> None:
    tables = MemoryTableRecovery(SOURCE, (SNAPSHOT,))
    recovery = TableRestore(tables, SOURCE, RUN)
    coordinator.restore_table(recovery)
    coordinator.validate_table(recovery, APPROVAL)
    prior = tables.state(DESTINATION)
    with pytest.raises(ValueError, match="Conflicting"):
        coordinator.validate_table(recovery, "b" * 64)
    with pytest.raises(PermissionError):
        prior.transact((StatePut(SNAPSHOT),))
    with pytest.raises(PermissionError):
        tables.state(DESTINATION)
    assert coordinator.validate_table(recovery, APPROVAL) == 1
    with pytest.raises(PermissionError):
        prior.transact((StatePut(SNAPSHOT),))


@pytest.mark.parametrize("missing", ["table/target", "validate/completed"])
def test_lost_binding_revokes_writers_before_replay(
    coordinator: RestoreOrchestrator, missing: str
) -> None:
    tables = MemoryTableRecovery(SOURCE, (SNAPSHOT,))
    recovery = TableRestore(tables, SOURCE, RUN)
    coordinator.restore_table(recovery)
    coordinator.validate_table(recovery, APPROVAL)
    prior = tables.state(DESTINATION)
    objects = coordinator.evidence.objects
    assert isinstance(objects, MemoryObjectStore)
    objects.mark_deleted(f"{RUN.prefix}{missing}.json")
    apply = Mock()
    with pytest.raises(ValueError, match="Missing"):
        coordinator.execute(RestoreStep.ADMISSIONS, apply)
    apply.assert_not_called()
    with pytest.raises(PermissionError):
        prior.transact((StatePut(SNAPSHOT),))
    with pytest.raises(PermissionError):
        tables.state(DESTINATION)


def test_replay_store_requires_current_validation_evidence(
    coordinator: RestoreOrchestrator,
) -> None:
    tables = MemoryTableRecovery(SOURCE, (SNAPSHOT,))
    recovery = TableRestore(tables, SOURCE, RUN)
    coordinator.restore_table(recovery)
    coordinator.validate_table(recovery, APPROVAL)
    prior = coordinator.replay_store(tables.restored)
    objects = coordinator.evidence.objects
    assert isinstance(objects, MemoryObjectStore)
    objects.mark_deleted(RUN.prefix + "validate/completed.json")
    with pytest.raises(ValueError, match="Missing validated recovery target"):
        coordinator.replay_store(tables.restored)
    with pytest.raises(PermissionError):
        prior.transact((StatePut(SNAPSHOT),))


def test_recovery_stream_rejects_replacement_under_the_same_name(
    coordinator: RestoreOrchestrator,
) -> None:
    client = Mock()
    target = _table("")
    client.describe_table.return_value = {"Table": target}
    tables = DynamoTableRecovery(client, lambda table, stream: True, coordinator.evidence)
    identity = _identity(target)
    tables.require_stream(DESTINATION, "stream", identity=identity)
    target["TableId"] = "replacement"
    with pytest.raises(ValueError, match="identity"):
        tables.require_stream(DESTINATION, "stream", identity=identity)


@pytest.mark.parametrize("remove", [False, True])
def test_restoring_celcer_requires_the_same_issuer_groups_after_restart(remove: bool) -> None:
    client = _client("")
    destination = RUN.table_name(TABLE)
    origin = {**ORIGIN, "TableName": TABLE}
    restored = {**_table(""), "TableName": destination}
    client.describe_table.side_effect = [
        {"Table": description}
        for description in (origin, restored, restored, origin, restored, origin, restored)
    ]
    evidence = RestoreEvidence(RUN, MemoryObjectStore())
    digest = sha256(b"issuer").hexdigest()
    groups = BulkRecoveryGroups((digest, None, None, None))
    initial = DynamoTableRecovery(client, lambda table, stream: True, evidence, bulk_groups=groups)
    initial.restore(TABLE, destination, POINT)
    initial.validate(TABLE, destination, POINT)
    assert initial.state(destination).bulk_groups.group("issuer") == 0
    changed = BulkRecoveryGroups() if remove else BulkRecoveryGroups((None, digest, None, None))
    resumed = DynamoTableRecovery(client, lambda table, stream: True, evidence, bulk_groups=changed)
    with pytest.raises(ValueError, match="Conflicting PITR request"):
        resumed.validate(TABLE, destination, POINT)
    with pytest.raises(PermissionError):
        resumed.state(destination)


PILOT_SOURCE = "invoicing-production"
PILOT_GROUPS = BulkRecoveryGroups.for_pilot("pilot")


@pytest.mark.parametrize(
    "environment,generation,groups",
    [
        (FiscalEnvironment.CERTIFICATION, 8, PILOT_GROUPS),
        (FiscalEnvironment.PRODUCTION, None, PILOT_GROUPS),
        (FiscalEnvironment.PRODUCTION, 8, BulkRecoveryGroups()),
        (FiscalEnvironment.PRODUCTION, 8, BulkRecoveryGroups(PILOT_GROUPS.slots[::-1])),
    ],
)
def test_pilot_rejects_inconsistent_recovery_before_pitr(
    environment: FiscalEnvironment, generation: int | None, groups: BulkRecoveryGroups
) -> None:
    client = _client("")
    run = replace(RUN, environment=environment)
    tables = DynamoTableRecovery(
        client,
        lambda table, stream: True,
        RestoreEvidence(run, MemoryObjectStore()),
        worker_generation=generation,
        bulk_groups=groups,
    )
    with pytest.raises(ValueError, match="pilot recovery"):
        tables.restore(PILOT_SOURCE, run.table_name(PILOT_SOURCE), POINT)
    client.describe_table.assert_not_called()
    client.restore_table_to_point_in_time.assert_not_called()


def test_pilot_restoration_preserves_writer_condition_and_group_with_immediate_feed() -> None:
    run = replace(RUN, environment=FiscalEnvironment.PRODUCTION)
    destination = run.table_name(PILOT_SOURCE)
    client = _client("")
    origin = {**ORIGIN, "TableName": PILOT_SOURCE}
    target = {**_table(""), "TableName": destination}
    client.describe_table.side_effect = [
        {"Table": table} for table in (origin, target, target, origin, target)
    ]
    tables = DynamoTableRecovery(
        client,
        lambda table, stream: True,
        RestoreEvidence(run, MemoryObjectStore()),
        worker_generation=8,
        bulk_groups=PILOT_GROUPS,
    )
    tables.restore(PILOT_SOURCE, destination, POINT)
    tables.validate(PILOT_SOURCE, destination, POINT)
    with pytest.raises(PermissionError):
        tables.state(PILOT_SOURCE).transact((StatePut(SNAPSHOT),))
    writer = tables.state(destination)
    assert writer.transaction_limit == 99 and not writer.deferred_feed
    batch = StateItem(
        StateKey("BATCH#pilot", "HEADER"),
        {"issuerId": "pilot", "dueShard": "DUE#PRODUCTION#01", "dueAt": 1},
    )
    writer.transact((StatePut(batch),))
    write, guard = client.transact_write_items.call_args.kwargs["TransactItems"]
    assert write["Put"]["Item"]["dueShard"] == {"S": "DUE#PRODUCTION#B04"}
    assert guard["ConditionCheck"]["TableName"] == destination
    assert {"N": "8"} in guard["ConditionCheck"]["ExpressionAttributeValues"].values()
