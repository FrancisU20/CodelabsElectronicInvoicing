from dataclasses import dataclass

from invoicing.application.restore.switch_inventory import SwitchInventory


@dataclass
class MemorySwitchReader:
    inventory: SwitchInventory
    reads: int = 0

    def __call__(self) -> SwitchInventory:
        self.reads += 1
        return self.inventory
