from invoicing.ports.write_conflict import WriteConflict


class ScriptedWriteConflicts:
    def __init__(self) -> None:
        self._remaining = 0

    def arm(self, count: int) -> None:
        if type(count) is not int or count < 0:
            raise ValueError("Write conflict count must be a nonnegative integer")
        self._remaining = count

    def raise_if_armed(self) -> None:
        if self._remaining > 0:
            self._remaining -= 1
            raise WriteConflict("Write interrupted by a concurrent operation")
