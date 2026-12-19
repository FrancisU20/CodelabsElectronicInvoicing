from collections.abc import Callable, Iterator
from datetime import datetime
from hashlib import sha256
from typing import TYPE_CHECKING

from invoicing.adapters.dynamodb.dynamo_state_store import DUE_INDEX, DynamoStateStore
from invoicing.adapters.dynamodb.state_codec import read_key
from invoicing.application.restore.restore_evidence import RestoreEvidence
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.state.state_key import StateKey

if TYPE_CHECKING:
    from mypy_boto3_dynamodb import DynamoDBClient
    from mypy_boto3_dynamodb.type_defs import TableDescriptionTypeDef

RECOVERY_DAYS = 35
PROVENANCE = "table/provenance"


class DynamoTableRecovery:
    def __init__(
        self,
        client: "DynamoDBClient",
        verify_isolated_access: Callable[[str, str], bool],
        evidence: RestoreEvidence,
    ) -> None:
        self._client = client
        self._evidence = evidence
        self._verify_isolated_access = verify_isolated_access

    def require_context(
        self, objects: ObjectStore, prefix: str, generation: int, point: datetime
    ) -> None:
        run = self._evidence.run
        if objects is not self._evidence.objects or (prefix, generation, point) != (
            run.prefix,
            run.generation,
            run.point,
        ):
            raise ValueError("Conflicting PITR context")

    def verify_origin(self, source: str, destination: str, point: datetime) -> None:
        origin = self._origin(source, destination, point)
        self._require_restored(origin, destination)

    def require_stream(self, destination: str, stream: str) -> None:
        target = self._client.describe_table(TableName=destination)["Table"]
        if not stream or target.get("LatestStreamArn") != stream:
            raise ValueError("Wrong recovery stream")
        _require_streams(target)

    def restore(self, source: str, destination: str, point: datetime) -> None:
        origin = self._origin(source, destination, point)
        if self._evidence.read(PROVENANCE) is None:
            try:
                created = self._client.restore_table_to_point_in_time(
                    SourceTableName=source, TargetTableName=destination, RestoreDateTime=point
                )["TableDescription"]
            except self._client.exceptions.TableAlreadyExistsException:
                created = self._client.describe_table(TableName=destination)["Table"]
            self._evidence.bind(PROVENANCE, self._proof(origin, created, capture=True))
        self._require_restored(origin, destination)

    def _origin(self, source: str, destination: str, point: datetime) -> "TableDescriptionTypeDef":
        run = self._evidence.run
        if point.microsecond or point != run.point or destination != run.table_name(source):
            raise ValueError("Invalid PITR destination or point")
        return self._client.describe_table(TableName=source)["Table"]

    def _proof(
        self, origin: "TableDescriptionTypeDef", target: "TableDescriptionTypeDef", *, capture: bool
    ) -> dict[str, JsonValue]:
        run = self._evidence.run
        summary = target.get("RestoreSummary")
        if not origin.get("TableName") or target.get("TableName") != run.table_name(
            origin["TableName"]
        ):
            raise ValueError("Unexpected PITR table")
        if capture and not summary:
            raise ValueError("Missing PITR origin")
        if summary is not None and (
            summary.get("SourceTableArn") != origin.get("TableArn")
            or summary.get("RestoreDateTime") != run.point
            or summary.get("RestoreInProgress") is not (target.get("TableStatus") == "CREATING")
        ):
            raise ValueError("Invalid PITR summary")
        if target.get("TableStatus") not in ("CREATING", "ACTIVE") or origin.get(
            "TableArn"
        ) == target.get("TableArn"):
            raise ValueError("Unexpected PITR state")
        return {
            "source": _identity(origin),
            "destination": _identity(target),
            "point": run.point.isoformat(),
            "generation": run.generation,
        }

    def _require_restored(
        self, origin: "TableDescriptionTypeDef", destination: str
    ) -> "TableDescriptionTypeDef":
        target = self._client.describe_table(TableName=destination)["Table"]
        expected = self._proof(origin, target, capture=False)
        if target.get("TableStatus") != "ACTIVE" or self._evidence.read(
            PROVENANCE
        ) != canonical_json_bytes(expected):
            raise ValueError("Expected completed PITR from the frozen source")
        return target

    def validate(self, source: str, destination: str, point: datetime) -> None:
        origin = self._origin(source, destination, point)
        target = self._require_restored(origin, destination)
        _validate_indexes(target)
        _require_streams(target)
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


def _identity(table: "TableDescriptionTypeDef") -> str:
    resource = table.get("TableArn")
    identifier = table.get("TableId")
    if not resource or not identifier:
        raise ValueError("Missing PITR table identity")
    return sha256(canonical_json_bytes([resource, identifier])).hexdigest()


def _require_streams(target: "TableDescriptionTypeDef") -> None:
    streams = target.get("StreamSpecification")
    if (
        not streams
        or not streams["StreamEnabled"]
        or streams.get("StreamViewType") != "NEW_AND_OLD_IMAGES"
    ):
        raise ValueError("Invalid recovery stream")
