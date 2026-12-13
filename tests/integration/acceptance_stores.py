from dataclasses import dataclass

from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.state.state_store import StateStore


@dataclass(frozen=True, slots=True)
class AcceptanceStores:
    state: StateStore
    objects: ObjectStore
