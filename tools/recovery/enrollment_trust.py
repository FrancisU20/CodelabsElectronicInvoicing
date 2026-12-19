from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EnrollmentTrust:
    key: str
    revocations: bytes
