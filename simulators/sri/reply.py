from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Reply:
    status: str
    code: str = ""
    delay_ms: int = 0
    comprobante: bytes | None = None
