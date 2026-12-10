import json
from collections.abc import Mapping

from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed

CLAIMED = "CLAIMED"
VOIDED = "VOIDED"


class SeriesClaims:
    def __init__(self, store: ObjectStore) -> None:
        self._store = store

    def read(self, key: str) -> Mapping[str, JsonValue] | None:
        found = self._store.get(key)
        if found is None:
            return None
        record: JsonValue = json.loads(found.content)
        if not isinstance(record, dict):
            raise ValueError("Invalid fiscal claim")
        return record

    def reserve(self, key: str, record: dict[str, JsonValue]) -> Mapping[str, JsonValue]:
        try:
            self._store.put_if_absent(key, canonical_json_bytes(record))
        except PreconditionFailed:
            previous = self.read(key)
            if previous is None:
                raise
            return previous
        return record
