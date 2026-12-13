from enum import StrEnum


class ReceptionStatus(StrEnum):
    RECEIVED = "RECIBIDA"
    RETURNED = "DEVUELTA"
    PRE_SEND_FAILURE = "PRE_SEND_FAILURE"
    UNCERTAIN = "UNCERTAIN"
