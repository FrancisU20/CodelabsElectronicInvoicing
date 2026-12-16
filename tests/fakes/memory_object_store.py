from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from itertools import count
from threading import RLock
from types import MappingProxyType

from invoicing.application.admission.manifest_lines import manifest_lines
from invoicing.application.admission.retention_window import INITIAL_RETENTION
from invoicing.ports.objects.listing_view import ListingView
from invoicing.ports.objects.object_page import ObjectPage
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_version import ObjectVersion
from invoicing.ports.objects.stored_object import StoredObject
from invoicing.ports.precondition_failed import PreconditionFailed
from tests.fakes.scripted_write_conflicts import ScriptedWriteConflicts


class MemoryObjectStore:
    def __init__(self) -> None:
        self._objects: dict[str, ObjectRef] = {}
        self._stored: dict[ObjectRef, StoredObject] = {}
        self.retention: dict[ObjectRef, datetime] = {}
        self.created: dict[ObjectRef, datetime] = {}
        self._versions = count(start=1)
        self._lock = RLock()
        self._conflicts = ScriptedWriteConflicts()

    def arm_write_conflicts(self, count: int) -> None:
        with self._lock:
            self._conflicts.arm(count)

    def expire(self, key: str, *, at: datetime | None = None) -> None:
        with self._lock:
            reference = self._objects[key]
            protected = self.retention.get(reference)
            if protected is not None and (at is None or at < protected):
                raise PreconditionFailed("Retention is active")
            self.retention.pop(reference, None)
            del self._stored[self._objects.pop(key)]

    def mark_deleted(self, key: str) -> None:
        with self._lock:
            del self._objects[key]

    def put_if_absent(
        self,
        key: str,
        content: bytes,
        *,
        tags: Mapping[str, str] | None = None,
        retain_until: datetime | None = None,
    ) -> ObjectRef:
        with self._lock:
            self._conflicts.raise_if_armed()
            if key in self._objects:
                raise PreconditionFailed("Object already exists")
            return self._put(key, content, tags, retain_until)

    def put_if_match(self, key: str, content: bytes, etag: str) -> ObjectRef:
        with self._lock:
            self._conflicts.raise_if_armed()
            existing = self.get(key)
            if not existing or not etag or existing.etag != etag:
                raise PreconditionFailed()
            return self._put(key, content, None, None)

    def _put(
        self,
        key: str,
        content: bytes,
        tags: Mapping[str, str] | None,
        retain_until: datetime | None,
    ) -> ObjectRef:
        reference = ObjectRef(key, str(next(self._versions)))
        self._objects[key] = reference
        if retain_until:
            self.retention[reference] = retain_until
            self.created[reference] = retain_until - INITIAL_RETENTION
        self._stored[reference] = StoredObject(
            reference, content, MappingProxyType(dict(tags or {})), sha256(content).hexdigest()
        )
        return reference

    def get(self, key: str, *, version_id: str | None = None) -> StoredObject | None:
        with self._lock:
            reference = self._objects.get(key) if version_id is None else ObjectRef(key, version_id)
            return self._stored.get(reference) if reference else None

    def list_prefix(
        self,
        prefix: str,
        *,
        limit: int,
        cursor: str | None = None,
        view: ListingView = ListingView.REFERENCES,
    ) -> ObjectPage:
        if not prefix or limit < 1 or (cursor is not None and not cursor.startswith(prefix)):
            raise ValueError("Invalid object page request")
        with self._lock:
            delimiter = "/" if view == ListingView.PREFIXES else None

            def group(key: str) -> str:
                tail = key.removeprefix(prefix)
                if delimiter and delimiter in tail:
                    return prefix + tail.partition(delimiter)[0] + delimiter
                return key

            entries = {group(key) for key in self._objects if key.startswith(prefix)}
            keys = sorted(key for key in entries if cursor is None or key > cursor)[: limit + 1]
            groups = tuple(key for key in keys[:limit] if delimiter and key.endswith(delimiter))
            page = tuple(self._objects[key] for key in keys[:limit] if key not in groups)
            dates = (
                {ref.key: self.created.get(ref, datetime.max.replace(tzinfo=UTC)) for ref in page}
                if view == ListingView.MODIFIED
                else {}
            )
            return ObjectPage(
                () if view != ListingView.REFERENCES else page,
                keys[limit - 1] if len(keys) > limit else None,
                groups,
                dates,
            )

    def set_tags(self, reference: ObjectRef, tags: Mapping[str, str]) -> None:
        with self._lock:
            stored = self._stored.get(reference)
            if stored is None:
                raise PreconditionFailed("Object version does not exist")
            self._stored[reference] = StoredObject(
                reference, stored.content, MappingProxyType(dict(tags)), stored.etag
            )

    def _content(self, reference: ObjectRef) -> bytes:
        stored = self.get(reference.key, version_id=reference.version_id)
        if stored is None:
            raise ValueError("Inaccessible manifest")
        return stored.content

    def size(self, reference: ObjectRef) -> int:
        return len(self._content(reference))

    def lines(self, reference: ObjectRef, *, span: range | None = None) -> Iterator[str]:
        content = self._content(reference)
        if span is not None:
            content = content[span.start : span.stop]
            if len(content) != len(span):
                raise ValueError("Unexpected manifest range")
        with BytesIO(content) as stream:
            yield from manifest_lines(stream.readline)

    def copy_manifest(
        self, source: ObjectRef, destination: str, retain_until: datetime
    ) -> ObjectRef:
        with self._lock:
            copied = self.put_if_absent(destination, self._content(source))
            self.retention[copied] = retain_until
            return copied

    def versions(self, prefix: str, after: str = "") -> Iterator[ObjectVersion]:
        with self._lock:
            return iter(
                sorted(
                    (
                        ObjectVersion(ref, stamp)
                        for ref, stamp in self.created.items()
                        if ref.key.startswith(prefix) and ref.key > after and ref in self._stored
                    ),
                    key=lambda entry: entry.reference.key,
                )
            )

    def protected_until(self, reference: ObjectRef) -> datetime | None:
        return self.retention.get(reference)

    def delete_version(self, reference: ObjectRef) -> None:
        with self._lock:
            if self._objects.get(reference.key) == reference:
                del self._objects[reference.key]
            self._stored.pop(reference, None)
            self.retention.pop(reference, None)
            self.created.pop(reference, None)

    def extend_retention(self, reference: ObjectRef, until: datetime) -> bool:
        with self._lock:
            previous = self.retention.get(reference)
            if previous is None and (
                reference not in self._stored or not reference.key.startswith("admissions/")
            ):
                raise PreconditionFailed("Missing object retention")
            if previous is not None and previous >= until:
                return False
            self.retention[reference] = until
            return True
