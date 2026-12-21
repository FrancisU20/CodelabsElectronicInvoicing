from collections.abc import Callable
from functools import partial
from re import fullmatch
from typing import TYPE_CHECKING

from invoicing.adapters.dynamodb.pilot_writer import PilotWriter
from invoicing.adapters.dynamodb.rehearsal_writer import (
    MAX_BUSINESS_ACTIONS,
    RESTORE_SUFFIX,
    RehearsalWriter,
)
from invoicing.adapters.dynamodb.rehearsal_writer import is_production_table as is_production_table
from invoicing.adapters.dynamodb.state_codec import SORT_KEY, key_fields, read_item, read_key
from invoicing.application.due_index import isolate_due
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.certificate_scope import DEV_CELCER
from invoicing.ports.state.bulk_recovery_groups import UNASSIGNED_GROUPS, BulkRecoveryGroups
from invoicing.ports.state.due_cursor import DueCursor
from invoicing.ports.state.due_page import DuePage
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_page import StatePage
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import DUE_PAGE_SIZE, TRANSACTION_ITEM_LIMIT, StateOperation
from invoicing.ports.write_conflict import WriteConflict

from .transaction_item import transaction_item

if TYPE_CHECKING:
    from mypy_boto3_dynamodb import DynamoDBClient
    from mypy_boto3_dynamodb.type_defs import QueryInputTypeDef

DUE_INDEX = "GSI_DUE"

FEED_PREFIX = "FEED#"


class DynamoStateStore:
    def __init__(
        self,
        client: "DynamoDBClient",
        table: str | RehearsalWriter | PilotWriter,
        *,
        metric: Callable[[str], None] | None = None,
        deferred_feed: bool = False,
        isolate_bulk: bool = False,
        bulk_groups: BulkRecoveryGroups = UNASSIGNED_GROUPS,
    ) -> None:
        if bulk_groups.slots and not isolate_bulk:
            raise ValueError("Recovery groups require isolated bulk processing")
        self.bulk_groups = bulk_groups
        self.isolate_bulk = isolate_bulk
        self.deferred_feed = deferred_feed
        self._client = client
        self._writer = None if isinstance(table, str) else table
        self._table = table if isinstance(table, str) else table.table
        self._metric = metric
        self._writable: Callable[[], bool] | None = None

    @classmethod
    def recovery(
        cls,
        client: "DynamoDBClient",
        table: str | RehearsalWriter,
        writable: Callable[[], bool],
        *,
        bulk_groups: BulkRecoveryGroups = UNASSIGNED_GROUPS,
    ) -> "DynamoStateStore":
        name = table if isinstance(table, str) else table.table
        pilot = bool(bulk_groups.slots) and is_production_table(name)
        celcer = (
            isinstance(table, str)
            and fullmatch(f"invoicing-{DEV_CELCER}" + RESTORE_SUFFIX, name) is not None
        )
        store = cls(
            client,
            table,
            deferred_feed=isinstance(table, RehearsalWriter) and not pilot,
            isolate_bulk=pilot or celcer,
            bulk_groups=bulk_groups,
        )
        store._writable = writable
        return store

    @property
    def transaction_limit(self) -> int:
        return MAX_BUSINESS_ACTIONS if self._writer else TRANSACTION_ITEM_LIMIT

    def get_strong(self, key: StateKey) -> StateItem | None:
        response = self._client.get_item(
            TableName=self._table, Key=key_fields(key), ConsistentRead=True
        )
        item = response.get("Item")
        return read_item(item) if item is not None else None

    def query_strong(
        self, key_range: StateRange, *, limit: int, after: str | None = None
    ) -> StatePage:
        request: QueryInputTypeDef = {
            "TableName": self._table,
            "ConsistentRead": True,
            "KeyConditionExpression": "PK = :partition AND SK BETWEEN :lower AND :upper",
            "ExpressionAttributeValues": {
                ":partition": {"S": key_range.partition_key},
                ":lower": {"S": key_range.lower_sort_key},
                ":upper": {"S": key_range.upper_sort_key},
            },
            "Limit": limit,
        }
        if key_range.equal is not None:
            field, expected = key_range.equal
            request["FilterExpression"] = "#field = :match"
            request["ExpressionAttributeNames"] = {"#field": field}
            request["ExpressionAttributeValues"] = {
                **request["ExpressionAttributeValues"],
                ":match": {"S": expected},
            }
        if after is not None:
            request["ExclusiveStartKey"] = key_fields(StateKey(key_range.partition_key, after))
        response = self._client.query(**request)
        last = response.get("LastEvaluatedKey")
        return StatePage(
            tuple(map(read_item, response.get("Items", ()))), last[SORT_KEY]["S"] if last else None
        )

    def query_due(
        self,
        shard: str,
        until_ms: int,
        cursor: DueCursor | None,
        *,
        newest_since: int | None = None,
    ) -> DuePage:
        request: QueryInputTypeDef = {
            "TableName": self._table,
            "IndexName": DUE_INDEX,
            "KeyConditionExpression": "dueShard = :shard AND dueAt <= :until",
            "ExpressionAttributeValues": {":shard": {"S": shard}, ":until": {"N": str(until_ms)}},
            "Limit": DUE_PAGE_SIZE,
        }
        if newest_since is not None:
            request["KeyConditionExpression"] = (
                "dueShard = :shard AND dueAt BETWEEN :since AND :until"
            )
            request["ExpressionAttributeValues"] = {
                **request["ExpressionAttributeValues"],
                ":since": {"N": str(newest_since)},
            }
            request["ScanIndexForward"] = False
        if cursor is not None:
            request["ExclusiveStartKey"] = {
                **key_fields(cursor.key),
                "dueShard": {"S": shard},
                "dueAt": {"N": str(cursor.due_at)},
            }
        response = self._client.query(**request)
        last = response.get("LastEvaluatedKey")
        next_cursor = DueCursor(int(last["dueAt"]["N"]), read_key(last)) if last else None
        return DuePage(tuple(map(read_key, response.get("Items", ()))), next_cursor)

    def transact(self, operations: tuple[StateOperation, ...]) -> None:
        if self.isolate_bulk:
            operations = tuple(map(partial(isolate_due, groups=self.bulk_groups), operations))
        if self._writable is not None and not self._writable():
            raise PermissionError("Inactive recovery writer")
        self._commit(self._writer.protect(operations) if self._writer else operations)
        if self._metric is not None and any(
            operation.key.partition_key.startswith(FEED_PREFIX) for operation in operations
        ):
            self._metric("FeedWrite")

    def _commit(self, operations: tuple[StateOperation, ...]) -> None:
        try:
            self._client.transact_write_items(
                TransactItems=[transaction_item(self._table, operation) for operation in operations]
            )
        except self._client.exceptions.TransactionCanceledException as error:
            reasons = error.response.get("CancellationReasons", [])
            if self._writer and (
                len(reasons) != len(operations) or reasons[-1].get("Code") != "None"
            ):
                if isinstance(self._writer, PilotWriter):
                    raise RuntimeError("Unverified pilot writer") from None
                raise RuntimeError("Unverified rehearsal writer") from None
            if self._metric is not None and any(
                operation.key.partition_key.startswith(FEED_PREFIX)
                and reason.get("Code") in {"ConditionalCheckFailed", "TransactionConflict"}
                for operation, reason in zip(operations, reasons, strict=False)
            ):
                self._metric("FeedWriteConflict")
            causes = {reason.get("Code") for reason in reasons}
            if "TransactionConflict" in causes and causes <= {
                "None",
                "TransactionConflict",
                "ConditionalCheckFailed",
            }:
                raise WriteConflict() from None
            if "ConditionalCheckFailed" in causes and causes <= {"None", "ConditionalCheckFailed"}:
                raise PreconditionFailed() from None
            raise
        except self._client.exceptions.TransactionConflictException:
            raise WriteConflict() from None
