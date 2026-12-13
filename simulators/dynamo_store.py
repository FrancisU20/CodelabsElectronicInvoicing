from time import time
from typing import TYPE_CHECKING

from simulators.simulator_record import SimulatorRecord

if TYPE_CHECKING:
    from mypy_boto3_dynamodb import DynamoDBClient
    from mypy_boto3_dynamodb.type_defs import AttributeValueTypeDef

RETENTION_SECONDS = 7 * 24 * 60 * 60


class DynamoStore:
    def __init__(self, client: "DynamoDBClient", table_name: str) -> None:
        self._client = client
        self._table_name = table_name

    def read(self, partition: str, sort_key: str) -> SimulatorRecord | None:
        reply = self._client.get_item(
            TableName=self._table_name,
            Key={"pk": {"S": partition}, "sk": {"S": sort_key}},
            ConsistentRead=True,
        )
        record = reply.get("Item")
        return _decode_record(record) if record else None

    def write(self, record: SimulatorRecord, *, unique: bool = False) -> bool:
        now = int(time())
        item: dict[str, AttributeValueTypeDef] = {
            "pk": {"S": record.partition},
            "sk": {"S": record.sort_key},
            "expiresAt": {"N": str(now + RETENTION_SECONDS)},
            "attributes": {"M": {name: {"S": value} for name, value in record.attributes.items()}},
        }
        if not unique:
            self._client.put_item(TableName=self._table_name, Item=item)
            return True
        try:
            self._client.put_item(
                TableName=self._table_name,
                Item=item,
                ConditionExpression="attribute_not_exists(pk) OR expiresAt <= :now",
                ExpressionAttributeValues={":now": {"N": str(now)}},
            )
        except self._client.exceptions.ConditionalCheckFailedException:
            return False
        return True

    def records(self, partition: str, prefix: str) -> tuple[SimulatorRecord, ...]:
        pages = self._client.get_paginator("query").paginate(
            TableName=self._table_name,
            ConsistentRead=True,
            KeyConditionExpression="pk = :partition AND begins_with(sk, :prefix)",
            ExpressionAttributeValues={":partition": {"S": partition}, ":prefix": {"S": prefix}},
        )
        return tuple(
            record
            for page in pages
            for item in page.get("Items", [])
            if (record := _decode_record(item)) is not None
        )


def _decode_record(item: "dict[str, AttributeValueTypeDef]") -> SimulatorRecord | None:
    if int(item["expiresAt"].get("N", "0")) <= int(time()):
        return None
    return SimulatorRecord(
        item["pk"].get("S", ""),
        item["sk"].get("S", ""),
        {name: value.get("S", "") for name, value in item["attributes"].get("M", {}).items()},
    )
