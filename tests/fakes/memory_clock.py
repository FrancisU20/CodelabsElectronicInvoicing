from datetime import UTC, datetime, timedelta


class MemoryClock:
    def __init__(self, instant: datetime, *, advance_on_read: timedelta = timedelta()) -> None:
        if instant.utcoffset() is None:
            raise ValueError("The clock requires a timezone-aware instant")
        self._instant = instant.astimezone(UTC)
        self.advance_on_read = advance_on_read

    def now(self) -> datetime:
        instant = self._instant
        self.advance(self.advance_on_read)
        return instant

    def advance(self, elapsed: timedelta) -> None:
        self._instant += elapsed
