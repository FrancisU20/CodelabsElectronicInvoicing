from dataclasses import replace
from hashlib import sha256
from secrets import token_hex

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.admission_writes import create
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.fiscal_generation import generation_can_process
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.series.series_document import SeriesDocument
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.application.signing.custody_records import (
    ACTIVE,
    COMPLETE,
    EXPIRES,
    FINGERPRINT,
    PENDING,
    REQUEST,
    SERIAL,
    STATUS,
    TOKEN_BYTES,
    custody_key,
    number,
    open_key,
    profile_for,
    snapshot,
    text_field,
)
from invoicing.application.signing.custody_watch import request_deadline
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.state.state_value import StateValue


def request_key(target: AdmissionTarget, identifier: str) -> str:
    return f"signing/{target.environment}/{target.issuer_id}/{identifier}"


def active_client(profile: StateItem, now: int) -> None:
    if (
        CustodyPolicy.read(profile.attributes).managed
        or profile.attributes.get(STATUS) != ACTIVE
        or number(profile, EXPIRES) <= now
    ):
        raise ValueError("No active client certificate")


def waiting_document(
    store: StateStore, progress: DocumentProgress, header: StateItem
) -> SeriesDocument:
    document = SeriesDocument.read(header, progress)
    if (
        document is None
        or not generation_can_process(store, progress.target, header)
        or not (
            document.status == FiscalStatus.NUMBER_CLAIMED
            or (
                document.granted_signing
                and document.status in {FiscalStatus.RETURNED, FiscalStatus.NOT_AUTHORIZED}
            )
        )
    ):
        raise ValueError("Document is not waiting for a signature")
    return document


class SigningExchange:
    def __init__(self, store: StateStore, objects: ObjectStore, clock: Clock) -> None:
        self.store = store
        self.objects = objects
        self.clock = clock

    def prepare(
        self, progress: DocumentProgress, header: StateItem, original: bytes
    ) -> OutboxEffect | bytes:
        try:
            document = waiting_document(self.store, progress, header)
            if REQUEST in header.attributes:
                return self._resume(progress, text_field(header, REQUEST))
            profile = profile_for(self.store, progress.target)
            active_client(profile, int(self.clock.now().timestamp()))
            if CustodyPolicy.read(header.attributes) != CustodyPolicy.read(profile.attributes):
                raise ValueError("Custody changed")
            return self._open(document, header, profile, original)
        except ValueError:
            raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH) from None

    def _open(
        self, document: SeriesDocument, header: StateItem, profile: StateItem, original: bytes
    ) -> OutboxEffect:
        progress = document.progress
        identifier = token_hex(TOKEN_BYTES)
        reference = self.objects.put_if_absent(request_key(progress.target, identifier), original)
        created = int(self.clock.now().timestamp())
        fields: dict[str, StateValue] = {
            "watchId": identifier,
            REQUEST: identifier,
            "documentId": progress.identifier,
            "revision": progress.revision,
            "originalKey": reference.key,
            "originalVersion": reference.version_id,
            "digest": sha256(original).hexdigest(),
            "state": PENDING,
            "createdAt": created,
            SERIAL: text_field(profile, SERIAL),
            FINGERPRINT: text_field(profile, FINGERPRINT),
        }
        guard = document.condition()
        condition = replace(guard, absent=guard.absent | {REQUEST})
        return OutboxEffect(
            (
                StateCheck(profile.key, (snapshot(profile),)),
                create(
                    request_deadline(progress.target.environment, created, identifier),
                    {REQUEST: identifier},
                ),
                StatePatch(header.key, StateChanges(assign={REQUEST: identifier}), (condition,)),
                create(custody_key(progress.target, f"REQUEST#{identifier}"), fields),
                create(open_key(progress.target, created, identifier), fields),
            )
        )

    def read(self, target: AdmissionTarget, identifier: str) -> StateItem:
        record = self.store.get_strong(custody_key(target, f"REQUEST#{identifier}"))
        if record is None:
            raise ValueError("Unknown request")
        return record

    def _resume(self, progress: DocumentProgress, identifier: str) -> OutboxEffect | bytes:
        record = self.read(progress.target, identifier)
        if (
            number(record, "revision") != progress.revision
            or text_field(record, "documentId") != progress.identifier
        ):
            raise ValueError("Stale revision")
        if text_field(record, "state") == PENDING:
            return OutboxEffect()
        if text_field(record, "state") != COMPLETE:
            raise ValueError("Request unavailable")
        return self.content(record, "signed", "signedDigest")

    def content(self, record: StateItem, prefix: str, digest: str) -> bytes:
        stored = self.objects.get(
            text_field(record, prefix + "Key"), version_id=text_field(record, prefix + "Version")
        )
        if stored is None or sha256(stored.content).hexdigest() != text_field(record, digest):
            raise ValueError("Invalid signing evidence")
        return stored.content

    def persist(self, path: str, signed: bytes) -> str:
        try:
            return self.objects.put_if_absent(path, signed).version_id
        except PreconditionFailed:
            stored = self.objects.get(path)
            if stored is None or stored.content != signed:
                raise
            return stored.reference.version_id
