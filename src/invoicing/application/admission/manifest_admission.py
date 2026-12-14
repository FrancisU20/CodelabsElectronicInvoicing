import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta

from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.batch_envelope import MANIFEST_MAX_BYTES, BatchEnvelope
from invoicing.application.admission.batch_manifest import BatchManifest
from invoicing.application.admission.batch_request import BatchRequest
from invoicing.application.admission.batch_uploads import staging_key
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.pending_admission import PendingAdmission
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue, json_object
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.objects.object_unavailable import ObjectUnavailable
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint

BEFORE_MANIFEST_COPY = FaultPoint("admission.before_manifest_copy")
AFTER_MANIFEST_COPY = FaultPoint("admission.after_manifest_copy")
BEFORE_MANIFEST_TAG = FaultPoint("admission.before_manifest_tag")
AFTER_MANIFEST_PROTECTION = FaultPoint("admission.after_manifest_protection")
ANCHOR_WINDOW = timedelta(days=35)
CLOSURE_WINDOW = timedelta(days=90)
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
        destination = _destination(request.scope.target, identifier)
        self._faults.hit(BEFORE_MANIFEST_COPY)
        copied = self._objects.copy_manifest(
            source, destination, self._clock.now() + ORPHAN_RETENTION
        )
        self._faults.hit(AFTER_MANIFEST_COPY)
        return replace(request, payload={**request.payload, "manifest": _reference(copied)})

    def protect(self, journal: AdmissionJournal, pending: PendingAdmission) -> None:
        reference = _pinned(journal, pending)
        if reference is None:
            return
        try:
            self._objects.extend_retention(reference, self._clock.now() + ANCHOR_WINDOW)
            self._faults.hit(BEFORE_MANIFEST_TAG)
            if journal.decision(pending.target, pending.admission_key) is not None:
                return
            self._objects.set_tags(reference, {"anchored": "true"})
            self._faults.hit(AFTER_MANIFEST_PROTECTION)
            decision = journal.decision(pending.target, pending.admission_key)
            if decision and decision.outcome == DecisionOutcome.ABANDONED:
                self._objects.set_tags(reference, {"anchored": "false"}, missing_ok=True)
        except (ObjectUnavailable, PreconditionFailed):
            raise AdmissionError(UNAVAILABLE) from None

    def abandon(self, journal: AdmissionJournal, pending: PendingAdmission) -> None:
        reference = _pinned(journal, pending)
        if reference is not None:
            self._objects.set_tags(reference, {"anchored": "false"}, missing_ok=True)


def _destination(target: AdmissionTarget, identifier: str) -> str:
    return f"manifests/{target.environment}/{target.issuer_id}/{identifier}.jsonl"


def _pinned(journal: AdmissionJournal, pending: PendingAdmission) -> ObjectRef | None:
    payload = journal.payload(pending.target, pending.admission_key, pending.document_id)
    if isinstance(payload.get("rows"), list) and "manifest" not in payload:
        return None
    try:
        reference = manifest_reference(payload)
    except ValueError:
        raise AdmissionError(UNAVAILABLE) from None
    if reference.key != _destination(pending.target, pending.document_id):
        raise AdmissionError(UNAVAILABLE)
    return reference


def extend_closed_manifest(
    objects: ObjectStore, payload: dict[str, JsonValue], closed_at: datetime
) -> None:
    if "manifest" in payload:
        objects.extend_retention(manifest_reference(payload), closed_at + CLOSURE_WINDOW)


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
