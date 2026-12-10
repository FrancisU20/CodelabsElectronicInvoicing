from enum import StrEnum


class AuthorizationStatus(StrEnum):
    AUTHORIZED = "AUTORIZADO"
    NOT_AUTHORIZED = "NO AUTORIZADO"
    NOT_FOUND = "NOT_FOUND"
    UNCERTAIN = "UNCERTAIN"
