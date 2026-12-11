from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WorkerSpec:
    component: str
    entrypoint: str
    timeout: int
    reserved: int | None = None
