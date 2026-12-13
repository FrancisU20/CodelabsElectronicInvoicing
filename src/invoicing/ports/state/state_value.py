from decimal import Decimal

type StateScalar = str | bool | int | Decimal | bytes | None
type StateValue = StateScalar | list[StateValue] | dict[str, StateValue]
