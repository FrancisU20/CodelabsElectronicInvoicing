from datetime import UTC, datetime, timedelta


class MemoryClock:
    def __init__(self, instant: datetime) -> None:
        if instant.utcoffset() is None:
            raise ValueError("The clock requires a timezone-aware instant")
        self._instant = instant.astimezone(UTC)

    def now(self) -> datetime:
        return self._instant

    def advance(self, elapsed: timedelta) -> None:
        self._instant += elapsed
