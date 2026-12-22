from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Provenance:
    ref: str
    commit: str
    run_id: str
