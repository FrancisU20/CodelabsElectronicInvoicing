from typing import Protocol

from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.stored_object import StoredObject


class ObjectStore(Protocol):
    def put_if_absent(self, key: str, content: bytes) -> ObjectRef: ...

    def get(self, key: str, *, version_id: str | None = None) -> StoredObject | None: ...
