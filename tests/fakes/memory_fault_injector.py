from threading import Lock

from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.injected_fault import InjectedFault


class MemoryFaultInjector:
    def __init__(self, armed: frozenset[FaultPoint] = frozenset()) -> None:
        self._armed = set(armed)
        self._lock = Lock()

    def hit(self, point: FaultPoint) -> None:
        with self._lock:
            if point in self._armed:
                self._armed.remove(point)
                raise InjectedFault(point)
