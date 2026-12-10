from typing import NewType, Protocol

FaultPoint = NewType("FaultPoint", str)


class FaultInjector(Protocol):
    def hit(self, point: FaultPoint) -> None: ...
