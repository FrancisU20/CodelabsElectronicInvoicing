from base64 import b64decode, b64encode
from hashlib import sha256
from json import loads

from invoicing.application.templates.template_channel import TemplateChannel
from invoicing.application.templates.template_evidence import TemplateEvidence
from invoicing.application.templates.template_revision import TemplateRevision
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.application.templates.template_snapshot import TemplateSnapshot
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed

TEMPLATE_EVIDENCE_PREFIX = "templates"


class TemplateArchive:
    def __init__(self, objects: ObjectStore) -> None:
        self._objects = objects

    def save(self, snapshot: TemplateSnapshot, *, candidate: bool = False) -> TemplateEvidence:
        revision = snapshot.revision
        content = _encode(snapshot)
        digest = sha256(content).hexdigest()
        key = _key(snapshot.scope, revision.channel, revision.number, digest if candidate else None)
        reference = self._write(key, content)
        return TemplateEvidence(reference, digest)

    def load(
        self, scope: TemplateScope, channel: TemplateChannel, evidence: TemplateEvidence
    ) -> TemplateSnapshot:
        reference = evidence.object_ref
        prefix = f"{TEMPLATE_EVIDENCE_PREFIX}/{scope.environment}/{scope.issuer_id}/{channel}/"
        if not reference.key.startswith(prefix):
            raise ValueError("Template evidence is outside its scope")
        stored = self._objects.get(reference.key, version_id=reference.version_id)
        if stored is None or sha256(stored.content).hexdigest() != evidence.digest:
            raise ValueError("Missing or invalid template evidence")
        snapshot = _decode(scope, channel, stored.content)
        revision = snapshot.revision.number
        if reference.key not in {
            _key(scope, channel, revision),
            _key(scope, channel, revision, evidence.digest),
        }:
            raise ValueError("Template evidence revision does not match")
        return snapshot

    def _write(self, key: str, content: bytes) -> ObjectRef:
        try:
            return self._objects.put_if_absent(key, content)
        except PreconditionFailed:
            stored = self._objects.get(key)
            if stored is None or stored.content != content:
                raise
            return stored.reference


def _key(
    scope: TemplateScope, channel: TemplateChannel, revision: int, digest: str | None = None
) -> str:
    prefix = f"{TEMPLATE_EVIDENCE_PREFIX}/{scope.environment}/{scope.issuer_id}/{channel}"
    filename = f"{revision}-{digest}" if digest is not None else str(revision)
    return f"{prefix}/{filename}.json"


def _encode(snapshot: TemplateSnapshot) -> bytes:
    return canonical_json_bytes(
        {
            "issuerId": snapshot.scope.issuer_id,
            "fiscalEnvironment": snapshot.scope.environment,
            "channel": snapshot.revision.channel,
            "revision": snapshot.revision.number,
            "template": {**snapshot.revision.attributes()},
            "logo": b64encode(snapshot.logo).decode("ascii") if snapshot.logo is not None else None,
        }
    )


def _decode(scope: TemplateScope, channel: TemplateChannel, content: bytes) -> TemplateSnapshot:
    record: JsonValue = loads(content)
    match record:
        case {
            "issuerId": issuer,
            "fiscalEnvironment": environment,
            "channel": archived_channel,
            "revision": int(revision),
            "template": dict(fields),
            "logo": logo,
        } if (
            issuer == scope.issuer_id
            and environment == scope.environment
            and archived_channel == channel
            and (logo is None or isinstance(logo, str))
        ):
            template_fields = {
                name: value for name, value in fields.items() if isinstance(value, str)
            }
            if len(template_fields) != len(fields):
                raise ValueError("Invalid archived template fields")
            return TemplateSnapshot(
                scope,
                TemplateRevision.read(revision, channel, template_fields),
                b64decode(logo, validate=True) if isinstance(logo, str) else None,
            )
        case _:
            raise ValueError("Invalid archived template definition")
