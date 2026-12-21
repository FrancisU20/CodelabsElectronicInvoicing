from dataclasses import replace
from itertools import groupby

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.delivery_journal import DeliveryJournal, delivery_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_retry import successor
from invoicing.application.delivery.unknown_delivery_attempt import UnknownDeliveryAttempt
from invoicing.application.document_effects import enqueue_turn
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.restore.delivery_evidence import DeliveryEvidence
from invoicing.application.restore.restore_orchestrator import RestoreOrchestrator
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore

REQUIRES_ATTEMPT = frozenset(
    {DeliveryStatus.SENT, DeliveryStatus.UNCERTAIN, DeliveryStatus.REJECTED}
)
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
        self._evidence = DeliveryEvidence(objects, attempts)
        self._journal = journal
        self._attempts = attempts
        self._delivery = delivery
        self._clock = clock

    def execute(self, restore: RestoreOrchestrator) -> int:
        return restore.execute(
            RestoreStep.DELIVERIES, lambda: self.recover(restore.run.environment)
        )

    def recover(self, environment: FiscalEnvironment) -> int:
        references = self._evidence.references(f"deliveries/{environment}/")
        groups = groupby(references, key=lambda reference: reference.key.rsplit("/", 1)[0])
        recovered = sum(self._recover_group(tuple(group), environment) for _, group in groups)
        self.reconcile(environment)
        return recovered

    def _recover_group(self, group: tuple[ObjectRef, ...], environment: FiscalEnvironment) -> bool:
        requests = tuple(entry for entry in group if entry.key.endswith("/request.json"))
        if len(requests) != 1:
            raise ValueError("Missing original delivery request")
        attempts = {
            entry.key.rsplit("/", 1)[1].split(".", 1)[0]
            for entry in group
            if entry.key.endswith((".attempt.json", ".result.json", ".blocked.json"))
        }
        return self._recover(self._request(requests[0], environment), attempts)

    def reconcile(self, environment: FiscalEnvironment) -> int:
        return self._evidence.reconcile(environment)

    def _request(self, reference: ObjectRef, environment: FiscalEnvironment) -> DeliveryNotice:
        _, _, document, request, _ = reference.key.split("/")
        header = self._store.get_strong(document_header_key(document))
        record = self._evidence.record(reference)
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

    def _recover(self, notice: DeliveryNotice, attempts: set[str]) -> bool:
        operation = _operation(notice)
        pending = enqueue_turn(
            notice.progress, self._clock.now(), operation=operation, intent_id=notice.intent_id
        )
        if operation in (DeliveryOperation.REDELIVERY, DeliveryOperation.CANCELLATION):
            fields = {**pending.state_item.attributes, "deliveryRequestId": notice.request_id}
            pending = replace(pending, state_item=replace(pending.state_item, attributes=fields))
        write, completed = self._pending(pending, notice.progress.target.environment)
        terminal = self._restore_attempt(notice, attempts, completed=completed)
        if attempts:
            raise ValueError("Missing delivery evidence for orphaned attempt")
        if not terminal and write is not None:
            self._store.transact((write,))
        return not terminal

    def _pending(
        self, pending: StatePut, environment: FiscalEnvironment
    ) -> tuple[StatePut | None, bool]:
        original = pending.state_item
        previous = self._store.get_strong(pending.key)
        if previous is None:
            return pending, False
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
        if existing.state == IntentStatus.PENDING:
            return None, False
        updated = {**original.attributes, "version": existing.next_version}
        write = StatePut(replace(original, attributes=updated), (existing.condition(),))
        return write, existing.state == IntentStatus.DONE

    def _restore_attempt(
        self, notice: DeliveryNotice, attempts: set[str], *, completed: bool
    ) -> bool:
        attempts.discard(notice.attempt_id)
        started = self._journal.started_at(notice)
        status = self._journal.recorded(notice)
        if self._journal.blocked(notice):
            if started is None or status is not None:
                raise ValueError("Missing delivery evidence for blocked attempt")
            resumed = self._journal.resume_blocked(notice, started)
            return self._restore_attempt(resumed, attempts, completed=completed)
        if started is not None:
            provider = self._journal.attempt_provider(notice)
            self._attempts.register(notice, provider, started=started)
            status = status or DeliveryStatus.UNCERTAIN
        if status is None:
            self._require_unattempted(notice, completed=completed)
            return False
        if started is None and status in REQUIRES_ATTEMPT:
            raise ValueError("Missing delivery evidence for result")
        row_status = self._project_result(notice, status)
        if status == DeliveryStatus.REJECTED and self._journal.retry_at(notice) is None:
            return True
        if started and self._allows_successor(notice, status):
            followup = successor(notice, started, confirmed=status == DeliveryStatus.REJECTED)
            if followup.attempt_id in attempts:
                return self._restore_attempt(followup, attempts, completed=completed)
            self._require_unattempted(followup, completed=False)
        return row_status in TERMINAL

    def _project_result(self, notice: DeliveryNotice, status: DeliveryStatus) -> DeliveryStatus:
        projection = self._delivery.ledger_effect(notice, status)
        if projection.operations:
            self._store.transact(projection.operations)
        row = self._store.get_strong(delivery_key(notice))
        if row is None or row.attributes.get("possibleDuplicate") is not notice.possible_duplicate:
            raise ValueError("Inconsistent delivery ledger")
        current = row.attributes.get("status")
        if not isinstance(current, str):
            raise ValueError("Missing delivery status")
        return DeliveryStatus(current)

    @staticmethod
    def _allows_successor(notice: DeliveryNotice, status: DeliveryStatus) -> bool:
        return notice.retry_attempt_id is None and status in (
            DeliveryStatus.UNCERTAIN,
            DeliveryStatus.REJECTED,
        )

    def _require_unattempted(self, notice: DeliveryNotice, *, completed: bool) -> None:
        row = self._store.get_strong(delivery_key(notice))
        if completed or (
            row is not None and row.attributes.get("status") != DeliveryStatus.DEFERRED_QUOTA
        ):
            raise ValueError("Missing delivery evidence")
        try:
            self._attempts.started_at(notice.progress.target.environment, notice.attempt_id)
        except UnknownDeliveryAttempt:
            return
        raise ValueError("Missing delivery evidence for indexed attempt")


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
