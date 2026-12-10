from collections.abc import Mapping
from typing import Protocol

from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.stored_object import StoredObject


class ObjectStore(Protocol):
    def put_if_absent(
        self, key: str, content: bytes, *, tags: Mapping[str, str] | None = None
    ) -> ObjectRef: ...

    def get(self, key: str, *, version_id: str | None = None) -> StoredObject | None: ...

    def set_tags(self, reference: ObjectRef, tags: Mapping[str, str]) -> None: ...
