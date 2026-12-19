from dataclasses import dataclass

from invoicing.application.restore.restore_run import RestoreRun
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed


@dataclass(frozen=True)
class RestoreEvidence:
    run: RestoreRun
    objects: ObjectStore

    def read(self, suffix: str) -> bytes | None:
        previous = self.objects.get(f"{self.run.prefix}{suffix}.json")
        return previous.content if previous else None

    def bind(self, suffix: str, fields: dict[str, JsonValue]) -> None:
        content = canonical_json_bytes(fields)
        try:
            self.objects.put_if_absent(f"{self.run.prefix}{suffix}.json", content)
        except PreconditionFailed:
            if self.read(suffix) != content:
                raise ValueError("Conflicting restore evidence") from None
