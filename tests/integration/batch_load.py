from dataclasses import dataclass
from json import dumps

from tests.acceptance.test_sign_invoice import PAYLOAD


@dataclass(frozen=True)
class LoadRun:
    run: str
    series: tuple[str, ...]
    first: int
    date: str


def manifest(config: LoadRun, size: int) -> bytes:
    run, series, first = config.run, config.series, config.first
    if len(set(series)) != len(series) or len(series) < 2:
        raise ValueError("Expected multiple distinct series")

    def line(position: int) -> str:
        offset, index = divmod(position, len(series))
        return dumps(
            {
                **PAYLOAD,
                "fechaEmision": config.date,
                "deliveryEmail": "load@example.test",
                "estab": series[index],
                "secuencial": f"{first + offset:09d}",
                "externalId": f"{run}-{position}",
            },
            separators=(",", ":"),
        )

    return "\n".join(map(line, range(size))).encode()
