from collections.abc import Iterator
from dataclasses import replace
from itertools import chain
from json import loads

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.delivery_journal import DeliveryJournal, delivery_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_retry import successor
from invoicing.application.document_effects import enqueue_turn
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.restore.restore_orchestrator import RestoreOrchestrator
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore

PAGE_SIZE = 500
TERMINAL = frozenset(
    {
        DeliveryStatus.DELIVERED,
        DeliveryStatus.COMPLAINED,
        DeliveryStatus.BOUNCED,
        DeliveryStatus.PHYSICAL_DELIVERY,
        DeliveryStatus.SUPPRESSED,
    }
)


class RestoreDeliveries:
    def __init__(
        self,
        store: StateStore,
        objects: ObjectStore,
        journal: DeliveryJournal,
        attempts: DeliveryAttemptIndex,
        *,
        delivery: DeliverNotice,
        clock: Clock,
    ) -> None:
        self._store = store
        self._objects = objects
        self._journal = journal
        self._attempts = attempts
        self._delivery = delivery
        self._clock = clock

    def execute(self, restore: RestoreOrchestrator) -> int:
        return restore.execute(
            RestoreStep.DELIVERIES, lambda: self.recover(restore.run.environment)
        )

    def recover(self, environment: FiscalEnvironment) -> int:
        requests = (
            self._request(reference, environment)
            for reference in self._list(f"deliveries/{environment}/")
            if reference.key.endswith("/request.json")
        )
        recovered = sum(map(self._recover, requests))
        self.reconcile(environment)
        return recovered

    def reconcile(self, environment: FiscalEnvironment) -> int:
        def replay(reference: ObjectRef) -> bool:
            record = self._evidence(reference)
            if record.get("environment") != environment:
                return False
            if not reference.key.endswith(f"/{record.get('eventId')}.json"):
                raise ValueError("Invalid email event path")
            self._attempts.replay(environment, record)
            return True

        return sum(map(replay, self._list("email-events/")))

    def _list(self, prefix: str) -> Iterator[ObjectRef]:
        cursor: str | None = None
        finished = False

        def read_page() -> tuple[ObjectRef, ...] | None:
            nonlocal cursor, finished
            if finished:
                return None
            page = self._objects.list_prefix(prefix, limit=PAGE_SIZE, cursor=cursor)
            cursor = page.next_cursor
            finished = cursor is None
            return page.objects

        return chain.from_iterable(iter(read_page, None))

    def _evidence(self, reference: ObjectRef) -> dict[str, JsonValue]:
        stored = self._objects.get(reference.key, version_id=reference.version_id)
        if stored is None:
            raise ValueError("Missing immutable delivery evidence")
        record: JsonValue = loads(stored.content)
        if not isinstance(record, dict):
            raise ValueError("Invalid delivery evidence")
        return record

    def _request(self, reference: ObjectRef, environment: FiscalEnvironment) -> DeliveryNotice:
        _, _, document, request, _ = reference.key.split("/")
        header = self._store.get_strong(document_header_key(document))
        record = self._evidence(reference)
        issuer = record.get("issuerId")
        revision = record.get("revision")
        if not isinstance(issuer, str) or type(revision) is not int or header is None:
            raise ValueError("Missing document for delivery")
        current = header.attributes.get("revision")
        if (
            header.attributes.get("issuerId") != issuer
            or header.attributes.get("fiscalEnvironment") != environment
            or type(current) is not int
            or not 1 <= revision <= current
        ):
            raise ValueError("Delivery outside restored document scope")
        progress = DocumentProgress(AdmissionTarget(issuer, environment), document, revision)
        notice = self._journal.restore(progress, request)
        if notice is None or notice.intent_id != record.get("intentId"):
            raise ValueError("Missing original delivery request")
        return notice

    def _recover(self, notice: DeliveryNotice) -> bool:
        operation = _operation(notice)
        pending = enqueue_turn(
            notice.progress, self._clock.now(), operation=operation, intent_id=notice.intent_id
        )
        if operation in (DeliveryOperation.REDELIVERY, DeliveryOperation.CANCELLATION):
            fields = {**pending.state_item.attributes, "deliveryRequestId": notice.request_id}
            pending = replace(pending, state_item=replace(pending.state_item, attributes=fields))
        write = self._pending(pending, notice.progress.target.environment)
        terminal = self._restore_attempt(notice)
        if not terminal and write is not None:
            self._store.transact((write,))
        return not terminal

    def _pending(self, pending: StatePut, environment: FiscalEnvironment) -> StatePut | None:
        original = pending.state_item
        previous = self._store.get_strong(pending.key)
        if previous is None:
            return pending
        existing = OutboxIntent.read(previous, environment)
        expected = OutboxIntent.read(original, environment)
        if (
            not existing
            or not expected
            or existing.message != expected.message
            or existing.operation != expected.operation
            or existing.revision != expected.revision
            or existing.delivery_request_id != expected.delivery_request_id
        ):
            raise ValueError("Conflicting restored delivery intent")
        if existing.state in (IntentStatus.DONE, IntentStatus.PENDING):
            return None
        updated = {**original.attributes, "version": existing.next_version}
        return StatePut(replace(original, attributes=updated), (existing.condition(),))

    def _restore_attempt(self, notice: DeliveryNotice) -> bool:
        started = self._journal.started_at(notice)
        status = self._journal.recorded(notice)
        if started is not None:
            if self._journal.blocked(notice):
                return self._restore_attempt(self._journal.resume_blocked(notice, started))
            provider = self._journal.attempt_provider(notice)
            self._attempts.register(notice, provider, started=started)
            status = status or DeliveryStatus.UNCERTAIN
        if status is None:
            return False
        projection = self._delivery.ledger_effect(notice, status)
        if projection.operations:
            self._store.transact(projection.operations)
        if (
            started
            and notice.retry_attempt_id is None
            and status in (DeliveryStatus.UNCERTAIN, DeliveryStatus.REJECTED)
        ):
            followup = successor(notice, started, confirmed=status == DeliveryStatus.REJECTED)
            if self._journal.started_at(followup) or self._journal.recorded(followup):
                return self._restore_attempt(followup)
        row = self._store.get_strong(delivery_key(notice))
        return bool(row and row.attributes.get("status") in TERMINAL)


def _operation(notice: DeliveryNotice) -> DeliveryOperation:
    if notice.request_id == f"initial-rev{notice.progress.revision}":
        return DeliveryOperation.INITIAL
    if notice.request_id == f"authorized-rev{notice.progress.revision}":
        return DeliveryOperation.AUTHORIZED
    for_client = (DeliveryOperation.REDELIVERY, DeliveryOperation.CANCELLATION)
    operation = next(
        (kind for kind in for_client if notice.request_id.startswith(f"{kind.lower()}-")), None
    )
    if not operation:
        raise ValueError("Unknown delivery request operation")
    return operation
