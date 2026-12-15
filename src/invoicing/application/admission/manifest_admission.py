import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta

from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.batch_envelope import MANIFEST_MAX_BYTES, BatchEnvelope
from invoicing.application.admission.batch_manifest import BatchManifest
from invoicing.application.admission.batch_request import BatchRequest
from invoicing.application.admission.batch_uploads import staging_key
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue, json_object
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint

BEFORE_MANIFEST_COPY = FaultPoint("admission.before_manifest_copy")
AFTER_MANIFEST_COPY = FaultPoint("admission.after_manifest_copy")
ORPHAN_RETENTION = timedelta(hours=24)


class ManifestAdmission:
    def __init__(self, objects: ObjectStore, clock: Clock, faults: FaultInjector) -> None:
        self._objects = objects
        self._clock = clock
        self._faults = faults

    def upload(self, scope: AdmissionScope, envelope: BatchEnvelope) -> BatchManifest:
        if not envelope.upload_id or not envelope.version_id:
            raise ValueError("Expected a versioned upload")
        source = ObjectRef(staging_key(scope, envelope.upload_id), envelope.version_id)
        if not 0 < self._objects.size(source) <= MANIFEST_MAX_BYTES:
            raise ValueError("Invalid manifest size")
        return BatchManifest(manifest_rows(self._objects, source), _reference(source))

    def copy(self, request: BatchRequest, identifier: str) -> BatchRequest:
        if "manifest" not in request.payload:
            return request
        source = manifest_reference(request.payload)
        scope = request.scope
        destination = f"manifests/{scope.environment}/{scope.issuer_id}/{identifier}.jsonl"
        self._faults.hit(BEFORE_MANIFEST_COPY)
        copied = self._objects.copy_manifest(
            source, destination, self._clock.now() + ORPHAN_RETENTION
        )
        self._faults.hit(AFTER_MANIFEST_COPY)
        return replace(request, payload={**request.payload, "manifest": _reference(copied)})


def _reference(reference: ObjectRef) -> dict[str, JsonValue]:
    return {"key": reference.key, "versionId": reference.version_id}


def manifest_reference(payload: dict[str, JsonValue]) -> ObjectRef:
    match payload:
        case {"manifest": {"key": str(key), "versionId": str(version)}} if (
            key and version and version != "null"
        ):
            return ObjectRef(key, version)
    raise ValueError("Expected a manifest version")


def manifest_rows(objects: ObjectStore, reference: ObjectRef) -> Iterator[PayloadValue]:
    return (json.loads(line, object_pairs_hook=json_object) for line in objects.lines(reference))
