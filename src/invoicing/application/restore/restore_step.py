from enum import StrEnum


class RestoreStep(StrEnum):
    FREEZE = "freeze"
    TABLE = "table"
    INVENTORY = "inventory"
    VALIDATE = "validate"
    ADMISSIONS = "admissions"
    OWNERS = "owners"
    REFERENCES = "references"
    SERIES = "series"
    DELIVERIES = "deliveries"
    CUTOVER = "cutover"
    CATCH_UP = "catch-up"
    SWITCH = "switch"


DEPENDENCIES = {
    RestoreStep.FREEZE: (),
    RestoreStep.TABLE: (RestoreStep.FREEZE,),
    RestoreStep.INVENTORY: (RestoreStep.FREEZE,),
    RestoreStep.VALIDATE: (RestoreStep.TABLE,),
    RestoreStep.ADMISSIONS: (RestoreStep.INVENTORY, RestoreStep.VALIDATE),
    RestoreStep.OWNERS: (RestoreStep.ADMISSIONS,),
    RestoreStep.REFERENCES: (RestoreStep.OWNERS,),
    RestoreStep.SERIES: (RestoreStep.REFERENCES,),
    RestoreStep.DELIVERIES: (RestoreStep.SERIES,),
    RestoreStep.CUTOVER: (RestoreStep.DELIVERIES,),
    RestoreStep.CATCH_UP: (RestoreStep.CUTOVER,),
    RestoreStep.SWITCH: (RestoreStep.CATCH_UP,),
}
MANUAL = frozenset({RestoreStep.FREEZE, RestoreStep.VALIDATE, RestoreStep.SWITCH})
