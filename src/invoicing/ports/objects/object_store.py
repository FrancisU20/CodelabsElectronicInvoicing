from collections.abc import Iterator, Mapping
from datetime import datetime
from typing import Protocol

from invoicing.ports.objects.object_page import ObjectPage
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.stored_object import StoredObject


class ObjectStore(Protocol):
    def put_if_absent(
        self, key: str, content: bytes, *, tags: Mapping[str, str] | None = None
    ) -> ObjectRef: ...

    def get(self, key: str, *, version_id: str | None = None) -> StoredObject | None: ...

    def list_prefix(self, prefix: str, *, limit: int, cursor: str | None = None) -> ObjectPage: ...

    def set_tags(
        self, reference: ObjectRef, tags: Mapping[str, str], *, missing_ok: bool = False
    ) -> None: ...

    def size(self, reference: ObjectRef) -> int: ...

    def lines(self, reference: ObjectRef) -> Iterator[str]: ...

    def copy_manifest(
        self, source: ObjectRef, destination: str, retain_until: datetime
    ) -> ObjectRef: ...

    def extend_retention(self, reference: ObjectRef, until: datetime) -> None: ...
