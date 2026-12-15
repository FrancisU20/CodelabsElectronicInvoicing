from dataclasses import replace
from datetime import datetime, timedelta

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.delivery.defer_reason import DeferReason
from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.delivery_backlog import DeliveryBacklog
from invoicing.application.delivery.delivery_journal import DeliveryJournal, delivery_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_retry import (
    ATTEMPT_LEASE,
    before_deadline,
    deferral_deadline,
    successor,
)
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.guarded_email_sender import GuardedEmailSender
from invoicing.application.delivery.mail_reputation import MailReputation
from invoicing.application.delivery.notice_email_template import NoticeEmailTemplate
from invoicing.application.document_effects import ABSENT, append_feed
from invoicing.application.due_index import epoch_ms
from invoicing.application.feed.feed_event_type import FeedEventType
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.domain.states.delivery_status import ORDINARY_TRANSITIONS, DeliveryStatus
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.email_content import EmailContent
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore


class DeliverNotice:
    def __init__(
        self,
        journal: DeliveryJournal,
        sender: GuardedEmailSender,
        clock: Clock,
        observer: TransitionObserver,
        *,
        store: StateStore,
        attempts: DeliveryAttemptIndex | None = None,
        reconcile_after: timedelta | None = None,
        reputation: MailReputation | None = None,
        email_template: NoticeEmailTemplate | None = None,
    ) -> None:
        self._journal = journal
        self._sender = sender
        self._clock = clock
        self._observer = observer
        self._store = store
        self._backlog = DeliveryBacklog(store)
        self._attempts = attempts
        self._reputation = reputation
        self._email_template = email_template
        if reconcile_after is not None and (reconcile_after < ATTEMPT_LEASE or attempts is None):
            raise ValueError(
                "Possible duplicate policy requires event reconciliation and a safe lease"
            )
        self._reconcile_after = reconcile_after

    def prepare(self, notice: DeliveryNotice) -> OutboxEffect:
        self._journal.request(notice)
        status = self._journal.recorded(notice)
        if status is not None:
            return self._resolve(notice, status)
        if notice.recipient is None:
            self._journal.result(notice, DeliveryStatus.PHYSICAL_DELIVERY, None)
            return self.ledger_effect(notice, DeliveryStatus.PHYSICAL_DELIVERY)
        started = self._journal.started_at(notice)
        if started is not None:
            if self._journal.blocked(notice):
                return self.prepare(self._journal.resume_blocked(notice, started))
            deadline = started + ATTEMPT_LEASE
            if self._clock.now() < deadline:
                return OutboxEffect(retry_at=epoch_ms(deadline))
            self._journal.result(notice, DeliveryStatus.UNCERTAIN, None)
            return self._resolve(notice, DeliveryStatus.UNCERTAIN)
        return self._send(notice, notice.recipient)

    def _send(self, notice: DeliveryNotice, recipient: str) -> OutboxEffect:
        issuer = notice.progress.target.issuer_id
        provider = self._sender.select(issuer, recipient)
        if isinstance(provider, DeferReason):
            return self._defer(notice, provider)
        if isinstance(provider, DeliveryStatus):
            if provider == DeliveryStatus.DEFERRED_QUOTA:
                return self._defer(notice)
            self._journal.result(notice, provider, None)
            return self.ledger_effect(notice, provider)
        if self._backlog.has_earlier(notice):
            return self._defer(notice)
        return self._submit(notice, provider, recipient)

    def _content(self, notice: DeliveryNotice) -> EmailContent | None:
        if notice.request_id.startswith(f"{DeliveryOperation.CANCELLATION.value.lower()}-"):
            return EmailContent(
                "Anulación de comprobante confirmada",
                "<p>Se confirmó la anulación del comprobante electrónico.</p>",
                "Se confirmó la anulación del comprobante electrónico.",
            )
        return self._email_template.render(notice) if self._email_template is not None else None

    def _submit(
        self, notice: DeliveryNotice, provider: EmailProvider, recipient: str
    ) -> OutboxEffect:
        content = self._content(notice)
        request = EmailSendRequest(
            notice.attempt_id, recipient, notice.attachments, content=content
        )
        claimed = False

        def claim() -> bool:
            nonlocal claimed
            claimed = self._claim(notice, provider)
            return claimed

        reply = self._sender.submit(
            notice.progress.target.issuer_id,
            provider,
            request,
            before_send=claim,
        )
        if reply is None:
            return OutboxEffect(retry_at=epoch_ms(self._clock.now() + ATTEMPT_LEASE))
        if isinstance(reply, DeferReason):
            if claimed:
                self._journal.mark_blocked(notice)
            return self._defer(notice, reply)
        if reply == DeliveryStatus.DEFERRED_QUOTA:
            return self._defer(notice)
        return self._finish_submission(notice, provider, reply)

    def _finish_submission(
        self,
        notice: DeliveryNotice,
        provider: EmailProvider,
        reply: EmailSendResult | DeliveryStatus,
    ) -> OutboxEffect:
        if isinstance(reply, DeliveryStatus):
            status, message_id = reply, None
        elif reply.status in {EmailSendStatus.REJECTED, EmailSendStatus.THROTTLED}:
            retry_at = (
                self._sender.circuit_deadline(provider)
                if reply.status == EmailSendStatus.THROTTLED and notice.retry_attempt_id is None
                else None
            )
            self._journal.result(notice, DeliveryStatus.REJECTED, None, retry_at=retry_at)
            return self._resolve(notice, DeliveryStatus.REJECTED)
        else:
            status = (
                DeliveryStatus.SENT
                if reply.status == EmailSendStatus.ACCEPTED
                else DeliveryStatus.SUPPRESSED
                if reply.status == EmailSendStatus.SUPPRESSED
                else DeliveryStatus.UNCERTAIN
            )
            message_id = reply.provider_message_id
        self._journal.result(notice, status, message_id)
        return self._resolve(notice, status)

    def _resolve(self, notice: DeliveryNotice, status: DeliveryStatus) -> OutboxEffect:
        if status == DeliveryStatus.SENT:
            self._count_sent(notice)
        if status == DeliveryStatus.REJECTED and notice.retry_attempt_id is None:
            retry_at = self._journal.retry_at(notice)
            if retry_at is not None:
                return self._reschedule(notice, DeliveryStatus.REJECTED, retry_at)
        wait = self._reconcile_after
        if (
            status != DeliveryStatus.UNCERTAIN
            or wait is None
            or notice.retry_attempt_id is not None
        ):
            return self.ledger_effect(notice, status)
        started = self._journal.started_at(notice)
        if started is None:
            raise ValueError("Uncertain delivery has no attempt")
        return self._reschedule(notice, status, started + wait, started)

    def _count_sent(self, notice: DeliveryNotice) -> None:
        started = self._journal.started_at(notice)
        if started is not None and self._reputation is not None:
            self._reputation.record(
                notice.progress.target.issuer_id, notice.attempt_id, started, DeliveryStatus.SENT
            )

    def _reschedule(
        self,
        notice: DeliveryNotice,
        status: DeliveryStatus,
        deadline: datetime | int,
        started: datetime | None = None,
    ) -> OutboxEffect:
        prior = self._store.get_strong(delivery_key(notice))
        retry_at = epoch_ms(deadline) if isinstance(deadline, datetime) else deadline
        if prior is None or prior.attributes.get("status") == DeliveryStatus.DEFERRED_QUOTA:
            return replace(self.ledger_effect(notice, status), retry_at=retry_at)
        if prior.attributes.get("status") != status:
            if status == DeliveryStatus.UNCERTAIN:
                return OutboxEffect()
            raise ValueError("Rejected attempt conflicts with its recorded status")
        if before_deadline(self._clock.now(), deadline):
            return OutboxEffect(retry_at=retry_at)
        started = started if started is not None else self._journal.started_at(notice)
        if started is None:
            raise ValueError("Rejected delivery has no attempt")
        return self.prepare(successor(notice, started, confirmed=status == DeliveryStatus.REJECTED))

    def _claim(self, notice: DeliveryNotice, provider: EmailProvider) -> bool:
        if notice.retry_attempt_id is not None:
            prior = self._store.get_strong(delivery_key(replace(notice, retry_attempt_id=None)))
            expected = (
                DeliveryStatus.REJECTED if notice.confirmed_rejection else DeliveryStatus.UNCERTAIN
            )
            if prior is None or prior.attributes.get("status") != expected:
                return False
        started = self._clock.now()
        if not self._journal.attempted(notice, provider, started):
            return False
        if self._attempts is not None:
            self._attempts.register(notice, provider, started=started)
        return True

    def remove_backlog(self, notice: DeliveryNotice) -> OutboxEffect:
        current = self._store.get_strong(delivery_key(notice))
        return OutboxEffect(self._backlog.update(notice, current, None))

    def _defer(
        self, notice: DeliveryNotice, reason: DeferReason = DeferReason.QUOTA
    ) -> OutboxEffect:
        deadline = deferral_deadline(self._clock.now(), reason)
        current = self._store.get_strong(delivery_key(notice))
        if current is not None:
            return self._update_deferral(current, reason, deadline)
        header_key = document_header_key(notice.progress.identifier)
        header = self._store.get_strong(header_key)
        status = header.attributes.get("fiscalStatus") if header is not None else None
        if not isinstance(status, str) or status not in FiscalStatus:
            raise ValueError("Delivery document has no fiscal state")
        guard = StateCheck(
            header_key,
            (
                StateCondition(
                    equal={
                        "fiscalStatus": status,
                        "revision": notice.progress.revision,
                    }
                ),
            ),
        )
        feed = append_feed(
            self._store,
            notice.progress,
            FiscalStatus(status),
            self._clock.now(),
            event_type=FeedEventType.DELIVERY_DEFERRED,
        )
        effect = self.ledger_effect(
            notice,
            DeliveryStatus.DEFERRED_QUOTA,
            deferred_at=epoch_ms(self._clock.now()),
            defer_reason=reason,
        )
        return OutboxEffect((guard, *effect.operations, *feed), deadline)

    def _update_deferral(self, row: StateItem, reason: DeferReason, deadline: int) -> OutboxEffect:
        if row.attributes.get("status") != DeliveryStatus.DEFERRED_QUOTA:
            return OutboxEffect(retry_at=deadline)
        if row.attributes.get("deferReason") == reason:
            return OutboxEffect(retry_at=deadline)
        patch = StatePatch(
            row.key,
            StateChanges(assign={"deferReason": reason}),
            (StateCondition(equal={"status": DeliveryStatus.DEFERRED_QUOTA}),),
        )
        return OutboxEffect((patch,), deadline)

    def ledger_effect(
        self,
        notice: DeliveryNotice,
        status: DeliveryStatus,
        *,
        deferred_at: int | None = None,
        defer_reason: DeferReason | None = None,
    ) -> OutboxEffect:
        current = self._store.get_strong(delivery_key(notice))
        condition = ABSENT
        previous = DeliveryStatus.PENDING
        if current is not None:
            stored = current.attributes.get("status")
            if stored == status or (
                status in (DeliveryStatus.SENT, DeliveryStatus.UNCERTAIN)
                and "eventId" in current.attributes
                and stored
                in ORDINARY_TRANSITIONS[status] | ORDINARY_TRANSITIONS[DeliveryStatus.SENT]
            ):
                return OutboxEffect()
            if stored != DeliveryStatus.DEFERRED_QUOTA:
                raise ValueError("Delivery result conflicts with its recorded status")
            previous = DeliveryStatus.apply(
                Transition(
                    DeliveryStatus.DEFERRED_QUOTA,
                    DeliveryStatus.PENDING,
                    TransitionCause.QUOTA_RELOADED,
                ),
                self._observer,
            )
            condition = StateCondition(equal={"status": DeliveryStatus.DEFERRED_QUOTA})
        status = DeliveryStatus.apply(Transition(previous, status), self._observer)
        delivery = StateItem(
            delivery_key(notice),
            {
                "deliveryRequestId": notice.request_id,
                "deliveryAttemptId": notice.attempt_id,
                "issuerId": notice.progress.target.issuer_id,
                "revision": notice.progress.revision,
                "status": status,
                "authorized": notice.authorized,
                "possibleDuplicate": notice.possible_duplicate,
                **({"deferredAt": deferred_at} if deferred_at is not None else {}),
                **({"deferReason": defer_reason} if defer_reason is not None else {}),
            },
        )
        backlog = self._backlog.update(notice, current, deferred_at)
        return OutboxEffect((StatePut(delivery, (condition,)), *backlog))
