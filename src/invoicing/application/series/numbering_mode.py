from enum import StrEnum

from invoicing.ports.state.state_item import StateItem

MODE = "numberingMode"


class NumberingMode(StrEnum):
    EXTERNAL = "EXTERNAL"
    AUTOMATIC = "AUTOMATIC"

    @classmethod
    def read(cls, counter: StateItem | None) -> "NumberingMode":
        if counter is None:
            return cls.EXTERNAL
        value = counter.attributes.get(MODE, cls.EXTERNAL)
        if not isinstance(value, str):
            raise ValueError("Invalid numbering mode")
        return cls(value)
