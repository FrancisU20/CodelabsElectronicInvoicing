from enum import Enum, auto


class TransitionCause(Enum):
    STANDARD = auto()
    ACTIVATION = auto()
    ADMISSION_DECIDED = auto()
    WAIT = auto()
    PREDECESSOR_TAKES_TURN = auto()
    SKIP_GAP = auto()
    SKIP_WITH_TURN = auto()
    R1_WITH_NEW_ATTEMPT = auto()
    R3 = auto()
    CORRECTABLE_NEXT_REVISION = auto()
    QUOTA_RELOADED = auto()
    CLAIM_EXPIRED = auto()
    REPUBLISH_WITH_INCREMENT = auto()
    EFFECT_TRANSACTION = auto()
    LATE_REGRESSION = auto()
