from collections.abc import Callable
from dataclasses import dataclass

from invoicing.application.restore.switch_inventory import SwitchInventory
from invoicing.application.restore.switch_package import SwitchPackage
from invoicing.domain.hashing.canonical_json import JsonValue


@dataclass(frozen=True, slots=True)
class SwitchPlan:
    package: SwitchPackage
    expected: SwitchInventory
    generation_key: str
    verify_topology: Callable[[SwitchPackage, str, SwitchInventory, str], None]

    def require_target(self, generation: int) -> str:
        table = self.expected.require_target(generation)
        self.package.require_routes(self.expected)
        return table

    def fields(self, approval_digest: str) -> dict[str, JsonValue]:
        return {
            "digest": approval_digest,
            "plan": self.expected.digest(),
            "generationKey": self.generation_key,
            "package": self.package.digest,
        }
