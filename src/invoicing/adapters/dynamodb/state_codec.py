from decimal import Decimal
from typing import TYPE_CHECKING

from boto3.dynamodb.types import TypeSerializer

from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_value import StateValue

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.type_defs import AttributeValueTypeDef

PARTITION_KEY = "PK"
SORT_KEY = "SK"
SERIALIZER = TypeSerializer()


def serialize(value: StateValue) -> "AttributeValueTypeDef":
    encoded: AttributeValueTypeDef = SERIALIZER.serialize(value)
    return encoded


def key_fields(key: StateKey) -> "dict[str, AttributeValueTypeDef]":
    return {PARTITION_KEY: {"S": key.partition_key}, SORT_KEY: {"S": key.sort_key}}


def read_key(item: "dict[str, AttributeValueTypeDef]") -> StateKey:
    return StateKey(item[PARTITION_KEY]["S"], item[SORT_KEY]["S"])


def read_item(item: "dict[str, AttributeValueTypeDef]") -> StateItem:
    fields = {
        name: _value(value) for name, value in item.items() if name not in (PARTITION_KEY, SORT_KEY)
    }
    return StateItem(read_key(item), fields)


def _value(value: "AttributeValueTypeDef") -> StateValue:
    if "N" in value:
        number = Decimal(value["N"])
        return int(number) if number == number.to_integral_value() else number
    if "S" in value:
        return value["S"]
    if "BOOL" in value:
        return value["BOOL"]
    if "NULL" in value:
        return None
    if "B" in value:
        return bytes(value["B"])
    if "L" in value:
        return list(map(_value, value["L"]))
    if "M" in value:
        return {name: _value(nested) for name, nested in value["M"].items()}
    raise ValueError("Unsupported DynamoDB attribute")
