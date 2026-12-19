from dataclasses import replace
from hashlib import sha256
from secrets import token_hex

from invoicing.application.admission.admission_writes import create
from invoicing.application.admission.invoice_size_limits import (
    SIGNING_MARGIN_BYTES,
    UNSIGNED_XML_BYTES,
)
from invoicing.application.document_effects import enqueue_turn
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.application.signing.custody_records import (
    COMPLETE,
    FINGERPRINT,
    PENDING,
    PUBLIC,
    REQUEST,
    SERIAL,
    TOKEN_BYTES,
    custody_key,
    number,
    open_key,
    snapshot,
    text_field,
)
from invoicing.application.signing.custody_session import CustodySession
from invoicing.application.signing.custody_watch import request_deadline
from invoicing.application.signing.signing_exchange import (
    SigningExchange,
    active_client,
    request_key,
    waiting_document,
)
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.invoice_xml import InvoiceXml
from invoicing.ports.services.signature_validation import SignatureValidation
from invoicing.ports.services.signer_wire import encode_xml
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_range import StateRange

PAGE_SIZE = 25
PENDING_CONDITION = StateCondition(equal={"state": PENDING})


class ClientSigning:
    def __init__(
        self,
        session: CustodySession,
        exchange: SigningExchange,
        validation: SignatureValidation,
        renderer: InvoiceXml,
    ) -> None:
        self._session = session
        self._exchange = exchange
        self._validation = validation
        self._renderer = renderer

    def page(self, cursor: str | None) -> dict[str, JsonValue]:
        session = self._session
        profile = session.profile()
        active_client(profile, session.now)
        partition = custody_key(session.target, "OPEN#").partition_key
        page = session.store.query_strong(
            StateRange(partition, "OPEN#", "OPEN#~"),
            limit=PAGE_SIZE,
            after=f"OPEN#{cursor}" if cursor else None,
        )
        if cursor is None:
            heartbeat = number(page.items[0], "createdAt") if page.items else session.now
            session.store.transact(
                (
                    StatePatch(
                        profile.key,
                        StateChanges(assign={"connectorSeenAt": heartbeat}),
                        (snapshot(profile),),
                    ),
                )
            )
        return {
            "requests": [
                {
                    REQUEST: text_field(entry, REQUEST),
                    "revision": number(entry, "revision"),
                    "sha256": text_field(entry, "digest"),
                    "fingerprint": text_field(entry, FINGERPRINT),
                    "ageSeconds": session.now - number(entry, "createdAt"),
                }
                for entry in page.items
            ],
            "cursor": page.next_sort_key.removeprefix("OPEN#") if page.next_sort_key else None,
        }

    def _context(
        self, record: StateItem, *, reassign: bool = False
    ) -> tuple[StateItem, DocumentProgress, StateItem]:
        session = self._session
        profile = session.profile()
        active_client(profile, session.now)
        progress = DocumentProgress(
            session.target, text_field(record, "documentId"), number(record, "revision")
        )
        header = progress.current_header(session.store)
        if (
            header is None
            or text_field(header, REQUEST) != text_field(record, REQUEST)
            or text_field(record, "state") != PENDING
            or CustodyPolicy.read(header.attributes) != CustodyPolicy.read(profile.attributes)
        ):
            raise PreconditionFailed()
        waiting_document(session.store, progress, header)
        matches = all(
            text_field(record, field) == text_field(profile, field)
            for field in (SERIAL, FINGERPRINT)
        )
        if matches == reassign:
            raise PreconditionFailed()
        return profile, progress, header

    def download(self, identifier: str) -> dict[str, JsonValue]:
        record = self._exchange.read(self._session.target, identifier)
        self._context(record)
        return {
            "unsignedXml": encode_xml(self._exchange.content(record, "original", "digest")),
            "sha256": text_field(record, "digest"),
        }

    def complete(self, identifier: str, signed: bytes, digest: str) -> None:
        if (
            len(signed) > UNSIGNED_XML_BYTES + SIGNING_MARGIN_BYTES
            or sha256(signed).hexdigest() != digest
        ):
            raise ValueError("Invalid response digest or length")
        session = self._session
        record = self._exchange.read(session.target, identifier)
        if text_field(record, "state") == COMPLETE:
            if text_field(record, "signedDigest") == digest:
                return
            raise PreconditionFailed()
        profile, progress, header = self._context(record)
        self._validate(profile, record, header, signed)
        path = request_key(session.target, identifier) + "/" + digest
        version = self._exchange.persist(path, signed)
        changes = StateChanges(
            assign={
                "state": COMPLETE,
                "signedDigest": digest,
                "signedKey": path,
                "signedVersion": version,
            }
        )
        active_client(profile, session.now)
        try:
            session.store.transact(
                (
                    StateCheck(profile.key, (snapshot(profile),)),
                    StateCheck(header.key, (self._guard(header),)),
                    StatePatch(record.key, changes, (PENDING_CONDITION,)),
                    StateDelete(
                        open_key(session.target, number(record, "createdAt"), identifier),
                        (PENDING_CONDITION,),
                    ),
                    session.event(
                        "COMPLETE", text_field(record, SERIAL), text_field(record, FINGERPRINT)
                    ),
                    StateDelete(
                        request_deadline(
                            session.target.environment,
                            number(record, "createdAt"),
                            text_field(record, "watchId"),
                        )
                    ),
                    enqueue_turn(progress, session.clock.now()),
                )
            )
        except PreconditionFailed:
            winner = self._exchange.read(session.target, identifier)
            if winner.attributes.get("signedDigest") != digest:
                raise

    def _guard(self, header: StateItem) -> StateCondition:
        condition = StateCondition(
            equal={
                REQUEST: text_field(header, REQUEST),
                "revision": number(header, "revision"),
                "fiscalStatus": text_field(header, "fiscalStatus"),
                "accessKey": text_field(header, "accessKey"),
            }
        )
        if "grantedSigningRevision" in header.attributes:
            return replace(
                condition,
                equal={**condition.equal, "grantedSigningRevision": number(header, "revision")},
            )
        return condition

    def _validate(
        self, profile: StateItem, record: StateItem, header: StateItem, signed: bytes
    ) -> None:
        der = profile.attributes.get(PUBLIC)
        if not isinstance(der, bytes) or sha256(der).hexdigest() != text_field(record, FINGERPRINT):
            raise ValueError("Unregistered signing certificate")
        self._validation.expiration(der, self._session.clock.now())
        original = self._exchange.content(record, "original", "digest")
        self._validation.verify(der, original, signed)
        self._renderer.validate_signed(signed, text_field(header, "accessKey"))

    def reassign(self, identifier: str) -> dict[str, JsonValue]:
        session = self._session
        record = self._exchange.read(session.target, identifier)
        profile, _progress, header = self._context(record, reassign=True)
        replacement = token_hex(TOKEN_BYTES)
        fields = {
            **record.attributes,
            REQUEST: replacement,
            SERIAL: text_field(profile, SERIAL),
            FINGERPRINT: text_field(profile, FINGERPRINT),
        }
        session.store.transact(
            (
                StateCheck(profile.key, (snapshot(profile),)),
                StatePatch(
                    header.key, StateChanges(assign={REQUEST: replacement}), (self._guard(header),)
                ),
                StatePatch(
                    record.key, StateChanges(assign={"state": "REPLACED"}), (PENDING_CONDITION,)
                ),
                StateDelete(
                    open_key(session.target, number(record, "createdAt"), identifier),
                    (PENDING_CONDITION,),
                ),
                create(custody_key(session.target, f"REQUEST#{replacement}"), fields),
                create(open_key(session.target, number(record, "createdAt"), replacement), fields),
                session.event(
                    "REASSIGN", text_field(profile, SERIAL), text_field(profile, FINGERPRINT)
                ),
            )
        )
        return {REQUEST: replacement}
