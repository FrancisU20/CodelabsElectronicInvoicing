from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from invoicing.ports.objects.object_ref import ObjectRef


@dataclass(frozen=True, slots=True)
class ObjectPage:
    objects: tuple[ObjectRef, ...]
    next_cursor: str | None
    prefixes: tuple[str, ...] = ()
    modified: Mapping[str, datetime] = field(default_factory=dict)
