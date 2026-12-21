from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from json import loads

from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.recipient_cipher import RecipientCipher
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.templates.template_evidence import TemplateEvidence
from invoicing.application.templates.template_pin import TemplatePin
from invoicing.application.templates.template_snapshot import TemplateSnapshot
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.ulid import derive_ulid
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.state_key import StateKey


class DeliveryJournal:
    def __init__(self, objects: ObjectStore, cipher: RecipientCipher) -> None:
        self._objects = objects
        self._cipher = cipher

    def request(self, notice: DeliveryNotice) -> None:
        key = f"{notice.prefix}/request.json"
        binding: dict[str, JsonValue] = {
            "deliveryRequestId": notice.request_id,
            "intentId": notice.intent_id,
            "issuerId": notice.progress.target.issuer_id,
            "revision": notice.progress.revision,
            "origin": "client"
            if notice.request_id.startswith(f"{DeliveryOperation.REDELIVERY.value.lower()}-")
            else "system",
            **(
                {"documentType": notice.family}
                if notice.family is not DocumentFamily.INVOICE
                else {}
            ),
            "recipientHmac": self._cipher.fingerprint(notice.recipient)
            if notice.recipient
            else None,
        }
        encrypted = self._cipher.seal(notice.recipient, key) if notice.recipient else None
        self._put(key, {**binding, "recipientEncrypted": encrypted}, ignore={"recipientEncrypted"})

    def restore(self, progress: DocumentProgress, request_id: str) -> DeliveryNotice | None:
        prefix = f"deliveries/{progress.target.environment}/{progress.identifier}/{request_id}"
        key = f"{prefix}/request.json"
        row = self._read(key)
        if row is None:
            return None
        match row:
            case {
                "issuerId": issuer,
                "revision": revision,
                "deliveryRequestId": identity,
                "intentId": str(intent),
                "recipientEncrypted": encrypted,
                "recipientHmac": fingerprint,
            } if (
                issuer == progress.target.issuer_id
                and revision == progress.revision
                and identity == request_id
            ):
                if encrypted is not None and not isinstance(encrypted, str):
                    raise ValueError("Invalid encrypted delivery recipient")
                recipient = self._cipher.open(encrypted, key) if encrypted is not None else None
                expected = self._cipher.fingerprint(recipient) if recipient is not None else None
                if expected != fingerprint:
                    raise ValueError("Delivery recipient fingerprint mismatch")
                started = self._read(f"{prefix}/{intent}.attempt.json")
                attachments, authorized = _variant(started)
                return DeliveryNotice(
                    progress,
                    request_id,
                    intent,
                    recipient,
                    attachments,
                    authorized,
                    family=_document_family(row.get("documentType", DocumentFamily.INVOICE)),
                )
            case _:
                raise ValueError("Delivery request is outside its scope")

    def pin_email(
        self,
        notice: DeliveryNotice,
        candidate: Callable[[], TemplateEvidence | None],
        resolve: Callable[[TemplateEvidence], TemplateSnapshot],
    ) -> TemplateSnapshot | None:
        return TemplatePin(self._objects).select(
            f"{notice.prefix}/email-template.json", candidate, resolve
        )

    def attempted(self, notice: DeliveryNotice, provider: EmailProvider, now: datetime) -> bool:
        return self._put(
            f"{notice.prefix}/{notice.attempt_id}.attempt.json",
            {
                "deliveryAttemptId": notice.attempt_id,
                "intentId": notice.intent_id,
                "provider": provider,
                "authorized": notice.authorized,
                "possibleDuplicate": notice.possible_duplicate,
                "attachments": [
                    {"key": ref.key, "versionId": ref.version_id} for ref in notice.attachments
                ],
                "revision": notice.progress.revision,
                "at": now.isoformat(),
            },
            ignore={"at", "provider", "attachments", "authorized"},
        )

    def brevo_message(self, notice: DeliveryNotice, fingerprint: str) -> str | None:
        request = self._read(f"{notice.prefix}/request.json")
        if (
            not request
            or request.get("issuerId") != notice.progress.target.issuer_id
            or request.get("revision") != notice.progress.revision
            or request.get("intentId") != notice.intent_id
            or request.get("deliveryRequestId") != notice.request_id
            or request.get("recipientHmac") != fingerprint
            or self.attempt_provider(notice) != EmailProvider.BREVO
        ):
            raise ValueError("Invalid Brevo delivery evidence")
        if self.blocked(notice):
            return None
        outcome = self._read(f"{notice.prefix}/{notice.attempt_id}.result.json")
        if not outcome or outcome.get("deliveryAttemptId") != notice.attempt_id:
            raise ValueError("Missing Brevo outcome")
        status = outcome.get("status")
        if status in (DeliveryStatus.REJECTED, DeliveryStatus.SUPPRESSED):
            return None
        identity = outcome.get("messageId")
        if status != DeliveryStatus.SENT or not isinstance(identity, str) or not identity:
            raise ValueError("Unconfirmed Brevo outcome")
        return identity

    def recorded(self, notice: DeliveryNotice) -> DeliveryStatus | None:
        row = self._read(f"{notice.prefix}/{notice.attempt_id}.result.json")
        if row is None:
            return None
        status = row.get("status")
        if not isinstance(status, str) or row.get("deliveryAttemptId") != notice.attempt_id:
            raise ValueError("Invalid immutable email outcome")
        return DeliveryStatus(status)

    def recorded_after_deferrals(self, notice: DeliveryNotice) -> DeliveryStatus | None:
        status = self.recorded(notice)
        if status is not None or not self.blocked(notice):
            return status
        started = self.started_at(notice)
        if started is None:
            raise ValueError("Blocked delivery is missing its immutable attempt")
        return self.recorded_after_deferrals(self.resume_blocked(notice, started))

    def resume_blocked(self, notice: DeliveryNotice, started: datetime) -> DeliveryNotice:
        return replace(
            notice,
            resumed_attempt_id=derive_ulid(started, f"{notice.attempt_id}/issuer-suspension"),
        )

    def result(
        self,
        notice: DeliveryNotice,
        status: DeliveryStatus,
        message_id: str | None,
        *,
        retry_at: int | None = None,
    ) -> None:
        self._put(
            f"{notice.prefix}/{notice.attempt_id}.result.json",
            {
                "deliveryAttemptId": notice.attempt_id,
                "status": status,
                "messageId": message_id,
                **({"retryAt": retry_at} if retry_at is not None else {}),
            },
            ignore=set(),
        )

    def retry_at(self, notice: DeliveryNotice) -> int | None:
        row = self._read(f"{notice.prefix}/{notice.attempt_id}.result.json")
        deadline = row.get("retryAt") if row is not None else None
        if deadline is None:
            return None
        if type(deadline) is not int or deadline < 0:
            raise ValueError("Invalid rejected delivery deadline")
        return deadline

    def mark_blocked(self, notice: DeliveryNotice) -> None:
        self._put(
            f"{notice.prefix}/{notice.attempt_id}.blocked.json",
            {"deliveryAttemptId": notice.attempt_id},
            ignore=set(),
        )

    def blocked(self, notice: DeliveryNotice) -> bool:
        row = self._read(f"{notice.prefix}/{notice.attempt_id}.blocked.json")
        if row is None:
            return False
        if row.get("deliveryAttemptId") != notice.attempt_id:
            raise ValueError("Invalid blocked delivery evidence")
        return True

    def attempt_provider(self, notice: DeliveryNotice) -> EmailProvider:
        record = self._read(f"{notice.prefix}/{notice.attempt_id}.attempt.json")
        if (
            record is None
            or record.get("intentId") != notice.intent_id
            or record.get("deliveryAttemptId") != notice.attempt_id
            or record.get("revision") != notice.progress.revision
            or record.get("possibleDuplicate") is not notice.possible_duplicate
        ):
            raise ValueError("Attempt outside the delivery request")
        provider = record.get("provider")
        if not isinstance(provider, str):
            raise ValueError("Invalid delivery provider")
        return EmailProvider(provider)

    def started_at(self, notice: DeliveryNotice) -> datetime | None:
        row = self._read(f"{notice.prefix}/{notice.attempt_id}.attempt.json")
        if row is None:
            return None
        stamp = row.get("at")
        if not isinstance(stamp, str):
            raise ValueError("Invalid immutable email attempt")
        return datetime.fromisoformat(stamp)

    def _read(self, key: str) -> dict[str, JsonValue] | None:
        stored = self._objects.get(key)
        if stored is None:
            return None
        record: JsonValue = loads(stored.content)
        if not isinstance(record, dict):
            raise ValueError("Invalid delivery evidence")
        return record

    def _put(self, key: str, content: dict[str, JsonValue], *, ignore: set[str]) -> bool:
        try:
            self._objects.put_if_absent(key, canonical_json_bytes(content))
        except PreconditionFailed:
            stored = self._read(key)
            if stored is None or any(
                stored.get(field) != value
                for field, value in content.items()
                if field not in ignore
            ):
                raise ValueError("Conflicting immutable delivery evidence") from None
            return False
        return True


def delivery_key(notice: DeliveryNotice) -> StateKey:
    return StateKey(
        f"DOC#{notice.progress.identifier}",
        f"DELIVERY#{notice.request_id}#{notice.queued_attempt_id}",
    )


def _reference(value: JsonValue) -> ObjectRef:
    match value:
        case {"key": str(key), "versionId": str(version)}:
            return ObjectRef(key, version)
        case _:
            raise ValueError("Invalid delivery attachment reference")


def _variant(record: dict[str, JsonValue] | None) -> tuple[tuple[ObjectRef, ...], bool]:
    if record is None:
        return (), False
    match record:
        case {"attachments": list(attachments), "authorized": bool(authorized)}:
            return tuple(map(_reference, attachments)), authorized
        case _:
            raise ValueError("Invalid immutable delivery variant")


def _document_family(value: JsonValue) -> DocumentFamily:
    if not isinstance(value, str):
        raise ValueError("Invalid delivery document type")
    return DocumentFamily(value)
