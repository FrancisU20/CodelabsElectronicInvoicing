from collections.abc import Iterator, Mapping
from datetime import datetime
from typing import Protocol

from invoicing.ports.objects.listing_view import ListingView
from invoicing.ports.objects.object_page import ObjectPage
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_version import ObjectVersion
from invoicing.ports.objects.stored_object import StoredObject


class ObjectStore(Protocol):
    def put_if_absent(
        self,
        key: str,
        content: bytes,
        *,
        tags: Mapping[str, str] | None = None,
        retain_until: datetime | None = None,
    ) -> ObjectRef: ...

    def put_if_match(self, key: str, content: bytes, etag: str) -> ObjectRef: ...

    def get(self, key: str, *, version_id: str | None = None) -> StoredObject | None: ...

    def list_prefix(
        self,
        prefix: str,
        *,
        limit: int,
        cursor: str | None = None,
        view: ListingView = ListingView.REFERENCES,
    ) -> ObjectPage: ...

    def set_tags(self, reference: ObjectRef, tags: Mapping[str, str]) -> None: ...

    def size(self, reference: ObjectRef) -> int: ...

    def lines(self, reference: ObjectRef, *, span: range | None = None) -> Iterator[str]: ...

    def copy_manifest(
        self, source: ObjectRef, destination: str, retain_until: datetime
    ) -> ObjectRef: ...

    def versions(self, prefix: str, after: str = "") -> Iterator[ObjectVersion]: ...
    def protected_until(self, reference: ObjectRef) -> datetime | None: ...
    def delete_version(self, reference: ObjectRef) -> None: ...

    def extend_retention(self, reference: ObjectRef, until: datetime) -> None: ...
