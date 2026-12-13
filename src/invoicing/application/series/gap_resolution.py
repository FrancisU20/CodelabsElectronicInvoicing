from enum import StrEnum


class GapResolution(StrEnum):
    WAIT = "WAIT"
    SKIP_AND_CONTINUE = "SKIP_AND_CONTINUE"
    TRANSMIT_OUT_OF_ORDER = "TRANSMIT_OUT_OF_ORDER"
