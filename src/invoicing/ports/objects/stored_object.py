from dataclasses import dataclass

from invoicing.ports.objects.object_ref import ObjectRef


@dataclass(frozen=True, slots=True)
class StoredObject:
    reference: ObjectRef
    content: bytes
