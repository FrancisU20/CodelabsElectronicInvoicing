from enum import StrEnum


class Gate(StrEnum):
    FREEZE = "FREEZE"
    VALIDATE = "VALIDATE"
    SWITCH = "SWITCH"
    RETURN = "RETURN"
