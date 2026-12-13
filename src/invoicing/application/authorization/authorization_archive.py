from datetime import datetime
from gzip import compress, decompress
from hashlib import sha256
from zlib import error as CompressionError

from invoicing.application.authorization.archived_authorization import ArchivedAuthorization
from invoicing.application.authorization.authorization_state import AuthorizationState
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.authorization_decision import AuthorizationDecision
from invoicing.ports.services.authorization_reply_classifier import AuthorizationReplyClassifier

DIGEST_TAG = "sha256"
RECORDED_TAG = "recorded-at"


class AuthorizationArchive:
    def __init__(self, objects: ObjectStore, classifier: AuthorizationReplyClassifier) -> None:
        self._objects = objects
        self._classifier = classifier

    def read(self, state: AuthorizationState, signed: bytes) -> ArchivedAuthorization | None:
        stored = self._objects.get(state.evidence_key)
        if stored is None:
            return None
        try:
            evidence = decompress(stored.content)
        except (OSError, EOFError, CompressionError) as error:
            raise ValueError("Invalid compressed authorization evidence") from error
        digest = sha256(evidence).hexdigest()
        if stored.tags.get(DIGEST_TAG) != digest:
            raise ValueError("Authorization evidence digest mismatch")
        environment = state.document.progress.target.environment
        decision = self._classifier.classify_evidence(
            environment, state.access_key, signed, evidence
        )
        recorded = stored.tags.get(RECORDED_TAG)
        if decision.status is None or recorded is None:
            raise ValueError("Existing authorization evidence is not definitive for this revision")
        return ArchivedAuthorization(
            decision.status,
            stored.reference,
            digest,
            decision.number,
            decision.timestamp or recorded,
            decision.timestamp,
            decision.rejection_codes,
        )

    def save(
        self,
        state: AuthorizationState,
        decision: AuthorizationDecision,
        signed: bytes,
        now: datetime,
    ) -> ArchivedAuthorization:
        if decision.status is None or decision.evidence is None:
            raise ValueError("Cannot archive an inconclusive authorization")
        digest = sha256(decision.evidence).hexdigest()
        tags = {DIGEST_TAG: digest, RECORDED_TAG: now.isoformat()}
        try:
            reference = self._objects.put_if_absent(
                state.evidence_key, compress(decision.evidence, mtime=0), tags=tags
            )
        except PreconditionFailed:
            existing = self.read(state, signed)
            if existing is None:
                raise
            return existing
        return ArchivedAuthorization(
            decision.status,
            reference,
            digest,
            decision.number,
            decision.timestamp or now.isoformat(),
            decision.timestamp,
            decision.rejection_codes,
        )
