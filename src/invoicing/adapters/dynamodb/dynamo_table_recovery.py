from collections.abc import Callable, Iterator
from datetime import datetime
from hashlib import sha256
from typing import TYPE_CHECKING

from invoicing.adapters.dynamodb.dynamo_state_store import (
    DUE_INDEX,
    DynamoStateStore,
    is_production_table,
)
from invoicing.adapters.dynamodb.rehearsal_writer import RehearsalWriter
from invoicing.adapters.dynamodb.state_codec import read_key
from invoicing.application.restore.restore_evidence import RestoreEvidence
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.bulk_recovery_groups import UNASSIGNED_GROUPS, BulkRecoveryGroups
from invoicing.ports.state.state_key import StateKey

if TYPE_CHECKING:
    from mypy_boto3_dynamodb import DynamoDBClient
    from mypy_boto3_dynamodb.type_defs import TableDescriptionTypeDef

RECOVERY_DAYS = 35
PROVENANCE = "table/provenance"
REQUEST = "table/restore-request"


class DynamoTableRecovery:
    def __init__(
        self,
        client: "DynamoDBClient",
        verify_isolated_access: Callable[[str, str], bool],
        evidence: RestoreEvidence,
        *,
        worker_generation: int | None = None,
        bulk_groups: BulkRecoveryGroups = UNASSIGNED_GROUPS,
    ) -> None:
        if worker_generation is not None and (
            type(worker_generation) is not int or worker_generation < 1
        ):
            raise ValueError("Invalid rehearsal generation")
        self._bulk_groups = bulk_groups
        self._generation = worker_generation
        self._validated: tuple[str, RehearsalWriter | str] | None = None
        self._client = client
        self._evidence = evidence
        self._verify_isolated_access = verify_isolated_access

    @property
    def worker_generation(self) -> int | None:
        return self._generation

    def revoke(self) -> None:
        self._validated = None

    def require_context(
        self, objects: ObjectStore, prefix: str, generation: int, point: datetime
    ) -> None:
        run = self._evidence.run
        if objects is not self._evidence.objects or (prefix, generation, point) != (
            run.prefix,
            run.generation,
            run.point,
        ):
            self._validated = None
            raise ValueError("Conflicting PITR context")

    def verify_origin(self, source: str, destination: str, point: datetime) -> None:
        previous = self._validated
        self._validated = None
        origin = self._origin(source, destination, point)
        self._require_restored(origin, destination)
        self._validated = previous

    def require_stream(self, destination: str, stream: str, *, identity: str | None = None) -> None:
        previous = self._validated
        self._validated = None
        target = self._client.describe_table(TableName=destination)["Table"]
        if not stream or target.get("LatestStreamArn") != stream:
            raise ValueError("Wrong recovery stream")
        if identity is not None and _identity(target) != identity:
            raise ValueError("Unexpected recovery table identity")
        _require_streams(target)
        self._validated = previous

    def restore(self, source: str, destination: str, point: datetime) -> None:
        self._validated = None
        origin = self._origin(source, destination, point)
        if self._evidence.read(PROVENANCE) is None:
            self._evidence.bind(REQUEST, self._request(origin, destination))
            try:
                created = self._client.restore_table_to_point_in_time(
                    SourceTableName=source, TargetTableName=destination, RestoreDateTime=point
                )["TableDescription"]
            except self._client.exceptions.TableAlreadyExistsException:
                created = self._client.describe_table(TableName=destination)["Table"]
            self._evidence.bind(PROVENANCE, self._proof(origin, created, capture=True))
        self._require_restored(origin, destination)

    def _request(self, origin: "TableDescriptionTypeDef", destination: str) -> dict[str, JsonValue]:
        run = self._evidence.run
        slots = self._bulk_groups.slots
        routing = (
            {"bulkRecoveryDigest": sha256(canonical_json_bytes(list(slots))).hexdigest()}
            if slots
            else {}
        )
        return {
            **routing,
            "source": _identity(origin),
            "destination": sha256(destination.encode()).hexdigest(),
            "point": run.point.isoformat(),
            "workerGeneration": self._generation,
            "run": run.run_id.hex,
        }

    def _origin(self, source: str, destination: str, point: datetime) -> "TableDescriptionTypeDef":
        run = self._evidence.run
        if point.microsecond or point != run.point or destination != run.table_name(source):
            raise ValueError("Invalid PITR destination or point")
        self._require_pilot_context(source)
        return self._client.describe_table(TableName=source)["Table"]

    def _require_pilot_context(self, source: str) -> None:
        slots = self._bulk_groups.slots
        if not is_production_table(source):
            if slots and self._generation is not None:
                raise ValueError("Unexpected pilot recovery source")
            return
        if self._evidence.run.environment != FiscalEnvironment.PRODUCTION:
            raise ValueError("Invalid pilot recovery environment")
        if not slots and self._generation is None:
            return
        if self._generation is None or not slots or not slots[0] or any(slots[1:]):
            raise ValueError("Invalid pilot recovery generation or group")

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
            **({"workerGeneration": self._generation} if self._generation is not None else {}),
        }

    def _require_restored(
        self, origin: "TableDescriptionTypeDef", destination: str
    ) -> "TableDescriptionTypeDef":
        target = self._client.describe_table(TableName=destination)["Table"]
        request = self._evidence.read(REQUEST)
        if (
            self._generation is not None or self._bulk_groups.slots or request is not None
        ) and request != canonical_json_bytes(self._request(origin, destination)):
            raise ValueError("Conflicting PITR request")
        expected = self._proof(origin, target, capture=False)
        if target.get("TableStatus") != "ACTIVE" or self._evidence.read(
            PROVENANCE
        ) != canonical_json_bytes(expected):
            raise ValueError("Expected completed PITR from the frozen source")
        return target

    def validate(self, source: str, destination: str, point: datetime) -> None:
        previous = self._validated
        self._validated = None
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
        writer: str | RehearsalWriter = destination
        if self._generation is not None:
            writer = RehearsalWriter(
                destination, _identity(target), self._evidence.run.run_id, self._generation
            )
        binding = (source, writer)
        self._validated = previous if previous == binding else binding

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
        validated = self._validated
        if validated is None:
            raise PermissionError("Missing physical recovery validation")
        source, writer = validated
        if table == source:
            return DynamoStateStore.recovery(
                self._client, table, lambda: False, bulk_groups=self._bulk_groups
            )
        destination = writer if isinstance(writer, str) else writer.table
        if table != destination:
            raise PermissionError("Unexpected recovery table")
        return DynamoStateStore.recovery(
            self._client,
            writer,
            lambda: self._validated is validated,
            bulk_groups=self._bulk_groups,
        )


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
