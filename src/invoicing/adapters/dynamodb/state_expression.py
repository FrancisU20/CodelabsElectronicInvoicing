from typing import TYPE_CHECKING

from invoicing.adapters.dynamodb.state_codec import PARTITION_KEY, serialize
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_value import StateValue

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.type_defs import AttributeValueTypeDef


class StateExpression:
    def __init__(self) -> None:
        self.names: dict[str, str] = {}
        self.values: dict[str, AttributeValueTypeDef] = {}

    def name(self, field: str) -> str:
        token = f"#n{len(self.names)}"
        self.names[token] = field
        return token

    def value(self, field: StateValue) -> str:
        token = f":v{len(self.values)}"
        self.values[token] = serialize(field)
        return token

    def conditions(self, alternatives: tuple[StateCondition, ...]) -> str:
        return " OR ".join(map(self._condition, alternatives))

    def update(self, changes: StateChanges) -> str:
        assign = ", ".join(
            f"{self.name(field)} = {self.value(value)}" for field, value in changes.assign.items()
        )
        remove = ", ".join(map(self.name, sorted(changes.remove)))
        increment = ", ".join(
            f"{self.name(field)} {self.value(value)}" for field, value in changes.increment.items()
        )
        return " ".join(
            f"{action} {terms}"
            for action, terms in (("SET", assign), ("REMOVE", remove), ("ADD", increment))
            if terms
        )

    def _condition(self, condition: StateCondition) -> str:
        exists = condition.item_exists
        keys = (
            []
            if exists is None
            else [f"attribute_{'exists' if exists else 'not_exists'}({self.name(PARTITION_KEY)})"]
        )
        predicates = (
            *keys,
            *(
                f"{self.name(field)} = {self.value(value)}"
                for field, value in condition.equal.items()
            ),
            *(f"attribute_not_exists({self.name(field)})" for field in sorted(condition.absent)),
            *(
                f"{self.name(field)} < {self.value(value)}"
                for field, value in condition.less_than.items()
            ),
        )
        return f"({' AND '.join(predicates)})"
