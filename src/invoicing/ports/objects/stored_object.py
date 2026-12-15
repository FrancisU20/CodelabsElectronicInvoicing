from collections.abc import Mapping
from dataclasses import dataclass, field

from invoicing.ports.objects.object_ref import ObjectRef


@dataclass(frozen=True, slots=True)
class StoredObject:
    reference: ObjectRef
    content: bytes
    tags: Mapping[str, str] = field(default_factory=dict)
    etag: str | None = field(default=None, compare=False)
