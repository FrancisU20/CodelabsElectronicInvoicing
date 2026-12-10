from collections.abc import Mapping
from itertools import count
from threading import Lock
from types import MappingProxyType

from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.stored_object import StoredObject
from invoicing.ports.precondition_failed import PreconditionFailed
from tests.fakes.scripted_write_conflicts import ScriptedWriteConflicts


class MemoryObjectStore:
    def __init__(self) -> None:
        self._objects: dict[str, StoredObject] = {}
        self._versions = count(start=1)
        self._lock = Lock()
        self._conflicts = ScriptedWriteConflicts()

    def arm_write_conflicts(self, count: int) -> None:
        with self._lock:
            self._conflicts.arm(count)

    def put_if_absent(
        self, key: str, content: bytes, *, tags: Mapping[str, str] | None = None
    ) -> ObjectRef:
        with self._lock:
            self._conflicts.raise_if_armed()
            if key in self._objects:
                raise PreconditionFailed("Object already exists")
            reference = ObjectRef(key, str(next(self._versions)))
            self._objects[key] = StoredObject(
                reference, content, MappingProxyType(dict(tags or {}))
            )
            return reference

    def get(self, key: str, *, version_id: str | None = None) -> StoredObject | None:
        with self._lock:
            stored = self._objects.get(key)
            if stored is None or (
                version_id is not None and stored.reference.version_id != version_id
            ):
                return None
            return stored

    def set_tags(self, reference: ObjectRef, tags: Mapping[str, str]) -> None:
        with self._lock:
            stored = self._objects.get(reference.key)
            if stored is None or stored.reference != reference:
                raise PreconditionFailed("Object version does not exist")
            self._objects[reference.key] = StoredObject(
                reference, stored.content, MappingProxyType(dict(tags))
            )
