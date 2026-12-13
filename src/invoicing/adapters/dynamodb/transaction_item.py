from typing import TYPE_CHECKING

from invoicing.adapters.dynamodb.expression_parameters import ExpressionParameters
from invoicing.adapters.dynamodb.state_codec import key_fields, serialize
from invoicing.adapters.dynamodb.state_expression import StateExpression
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.type_defs import TransactWriteItemTypeDef


def transaction_item(table: str, operation: StateOperation) -> "TransactWriteItemTypeDef":
    expression = StateExpression()
    condition = expression.conditions(operation.any_condition)
    key = key_fields(operation.key)
    update = expression.update(operation.changes) if isinstance(operation, StatePatch) else ""
    config: ExpressionParameters = {}
    if condition:
        config["ConditionExpression"] = condition
    if expression.names:
        config["ExpressionAttributeNames"] = expression.names
    if expression.values:
        config["ExpressionAttributeValues"] = expression.values
    match operation:
        case StatePut(state_item=stored):
            item = {**{name: serialize(value) for name, value in stored.attributes.items()}, **key}
            return {"Put": {"TableName": table, "Item": item, **config}}
        case StateDelete():
            return {"Delete": {"TableName": table, "Key": key, **config}}
        case StatePatch():
            return {
                "Update": {"TableName": table, "Key": key, "UpdateExpression": update, **config}
            }
        case StateCheck():
            config.pop("ConditionExpression", None)
            return {
                "ConditionCheck": {
                    "TableName": table,
                    "Key": key,
                    "ConditionExpression": condition,
                    **config,
                }
            }
