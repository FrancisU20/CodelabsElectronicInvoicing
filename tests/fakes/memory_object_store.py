from itertools import count
from threading import Lock

from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.stored_object import StoredObject
from invoicing.ports.precondition_failed import PreconditionFailed


class MemoryObjectStore:
    def __init__(self) -> None:
        self._objects: dict[str, StoredObject] = {}
        self._versions = count(start=1)
        self._lock = Lock()

    def put_if_absent(self, key: str, content: bytes) -> ObjectRef:
        with self._lock:
            if key in self._objects:
                raise PreconditionFailed("Object already exists")
            reference = ObjectRef(key, str(next(self._versions)))
            self._objects[key] = StoredObject(reference, content)
            return reference

    def get(self, key: str, *, version_id: str | None = None) -> StoredObject | None:
        with self._lock:
            stored = self._objects.get(key)
            if stored is None or (
                version_id is not None and stored.reference.version_id != version_id
            ):
                return None
            return stored
