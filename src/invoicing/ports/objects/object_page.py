from dataclasses import dataclass

from invoicing.ports.objects.object_ref import ObjectRef


@dataclass(frozen=True, slots=True)
class ObjectPage:
    objects: tuple[ObjectRef, ...]
    next_cursor: str | None
