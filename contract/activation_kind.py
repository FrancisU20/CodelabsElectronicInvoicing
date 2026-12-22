from enum import StrEnum


class ActivationKind(StrEnum):
    RELEASE = "release"
    ROLLBACK = "rollback"
