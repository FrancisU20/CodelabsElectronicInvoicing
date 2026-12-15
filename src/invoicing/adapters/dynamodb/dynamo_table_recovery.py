from collections.abc import Callable, Iterator
from contextlib import suppress
from datetime import datetime
from typing import TYPE_CHECKING

from invoicing.adapters.dynamodb.dynamo_state_store import DUE_INDEX, DynamoStateStore
from invoicing.adapters.dynamodb.state_codec import read_key
from invoicing.ports.state.state_key import StateKey

if TYPE_CHECKING:
    from mypy_boto3_dynamodb import DynamoDBClient
    from mypy_boto3_dynamodb.type_defs import TableDescriptionTypeDef

RECOVERY_DAYS = 35


class DynamoTableRecovery:
    def __init__(
        self,
        client: "DynamoDBClient",
        verify_isolated_access: Callable[[str, str], bool],
    ) -> None:
        self._client = client
        self._verify_isolated_access = verify_isolated_access

    def restore(self, source: str, destination: str, point: datetime) -> None:
        if source == destination or point.microsecond:
            raise ValueError("Expected a new table and whole-second PITR point")
        with suppress(self._client.exceptions.TableAlreadyExistsException):
            self._client.restore_table_to_point_in_time(
                SourceTableName=source, TargetTableName=destination, RestoreDateTime=point
            )
        self._require_restored(source, destination, point)

    def _require_restored(
        self, source: str, destination: str, point: datetime
    ) -> "TableDescriptionTypeDef":
        origin = self._client.describe_table(TableName=source)["Table"]
        target = self._client.describe_table(TableName=destination)["Table"]
        evidence = target.get("RestoreSummary")
        if (
            not evidence
            or evidence.get("SourceTableArn") != origin["TableArn"]
            or evidence["RestoreDateTime"] != point
            or evidence["RestoreInProgress"]
            or target["TableStatus"] != "ACTIVE"
            or target["TableArn"] == origin["TableArn"]
        ):
            raise ValueError("Expected completed PITR from the frozen source")
        return target

    def validate(self, source: str, destination: str, point: datetime) -> None:
        target = self._require_restored(source, destination, point)
        _validate_indexes(target)
        streams = target.get("StreamSpecification")
        if (
            not streams
            or not streams["StreamEnabled"]
            or streams.get("StreamViewType") != "NEW_AND_OLD_IMAGES"
        ):
            raise ValueError("Invalid recovery stream")
        if self._verify_isolated_access(target["TableArn"], target["LatestStreamArn"]) is not True:
            raise ValueError("Recovery IAM isolation not verified")
        ttl = self._client.describe_time_to_live(TableName=destination)["TimeToLiveDescription"]
        if ttl.get("TimeToLiveStatus") != "ENABLED" or ttl.get("AttributeName") != "expiresAt":
            raise ValueError("Invalid recovery TTL")
        backups = self._client.describe_continuous_backups(TableName=destination)
        recovery = backups["ContinuousBackupsDescription"]["PointInTimeRecoveryDescription"]
        if (
            recovery.get("PointInTimeRecoveryStatus") != "ENABLED"
            or recovery.get("RecoveryPeriodInDays") != RECOVERY_DAYS
        ):
            raise ValueError("Invalid recovery PITR")

    def inventory(self, table: str) -> Iterator[tuple[StateKey, bool]]:
        pages = self._client.get_paginator("scan").paginate(
            TableName=table,
            ConsistentRead=True,
            ProjectionExpression="PK, SK, expiresAt",
        )
        return (
            (read_key(record), "expiresAt" in record) for page in pages for record in page["Items"]
        )

    def state(self, table: str) -> DynamoStateStore:
        return DynamoStateStore(self._client, table)


def _validate_indexes(table: "TableDescriptionTypeDef") -> None:
    indexes = table.get("GlobalSecondaryIndexes", [])
    definitions = {
        entry["AttributeName"]: entry["AttributeType"] for entry in table["AttributeDefinitions"]
    }
    if (
        len(indexes) != 1
        or table.get("LocalSecondaryIndexes")
        or definitions != {"PK": "S", "SK": "S", "dueShard": "S", "dueAt": "N"}
        or {part["KeyType"]: part["AttributeName"] for part in table["KeySchema"]}
        != {"HASH": "PK", "RANGE": "SK"}
    ):
        raise ValueError("Invalid recovery schema")
    index = indexes[0]
    if (
        index.get("IndexName") != DUE_INDEX
        or index.get("IndexStatus") != "ACTIVE"
        or index["Projection"].get("ProjectionType") != "KEYS_ONLY"
        or {part["KeyType"]: part["AttributeName"] for part in index["KeySchema"]}
        != {"HASH": "dueShard", "RANGE": "dueAt"}
    ):
        raise ValueError("Invalid recovery index")
