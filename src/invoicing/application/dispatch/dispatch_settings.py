from dataclasses import dataclass
from datetime import timedelta

SEND_LEASE = timedelta(seconds=90)
R1_DELAY = timedelta(seconds=30)
RATE_TTL_SECONDS = 120
RECEIVE_OPERATION = "validarComprobante"
SLOTS_PER_CERTIFICATION = 4
ISSUER_SLOTS_PER_CERTIFICATION = 2
CERTIFICATION_CALL_RATE = 2


@dataclass(frozen=True, slots=True)
class DispatchSettings:
    environment_slots: int
    issuer_slots: int
    reserved_slots: int
    environment_rate: int
    issuer_rate: int
    reserved_rate: int
    shards: int

    def __post_init__(self) -> None:
        if not (
            0 <= self.reserved_slots <= self.environment_slots
            and 0 <= self.reserved_rate <= self.environment_rate
            and self.environment_slots > 0
            and self.issuer_slots > 0
            and self.issuer_rate > 0
            and 0 < self.shards <= self.environment_rate
        ):
            raise ValueError("Invalid SOAP limits")


CERTIFICATION_LIMITS = DispatchSettings(
    SLOTS_PER_CERTIFICATION,
    ISSUER_SLOTS_PER_CERTIFICATION,
    1,
    CERTIFICATION_CALL_RATE,
    CERTIFICATION_CALL_RATE,
    1,
    1,
)
