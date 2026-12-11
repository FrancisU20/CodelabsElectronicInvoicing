from invoicing.ports.services.fault_injector import FaultPoint


class NoFaults:
    def hit(self, point: FaultPoint) -> None:
        return None
