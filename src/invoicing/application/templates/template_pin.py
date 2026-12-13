from collections.abc import Callable
from json import loads

from invoicing.application.templates.template_evidence import TemplateEvidence
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed


class TemplatePin:
    def __init__(self, objects: ObjectStore) -> None:
        self._objects = objects

    def select[Resolved](
        self,
        key: str,
        candidate: Callable[[], TemplateEvidence | None],
        resolve: Callable[[TemplateEvidence], Resolved],
    ) -> Resolved | None:
        pinned = self._objects.get(key)
        if pinned is not None:
            return _resolve(_read(pinned.content), resolve)
        selection = candidate()
        resolved = _resolve(selection, resolve)
        attributes = selection.attributes() if selection is not None else {}
        try:
            self._objects.put_if_absent(key, canonical_json_bytes({**attributes}))
        except PreconditionFailed:
            pinned = self._objects.get(key)
            if pinned is None:
                raise
            return _resolve(_read(pinned.content), resolve)
        return resolved


def _resolve[Resolved](
    evidence: TemplateEvidence | None, resolve: Callable[[TemplateEvidence], Resolved]
) -> Resolved | None:
    return resolve(evidence) if evidence is not None else None


def _read(content: bytes) -> TemplateEvidence | None:
    attributes: JsonValue = loads(content)
    if not isinstance(attributes, dict):
        raise ValueError("Invalid template pin")
    reference = TemplateEvidence.read(attributes)
    if reference is None and attributes:
        raise ValueError("Invalid template pin")
    return reference
