from dataclasses import replace
from datetime import timedelta

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.delivery_journal import DeliveryJournal
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_source import DeliverySource
from invoicing.application.document_actions.cancellation_state import (
    CANCELLATION_STATE,
    CancellationState,
)
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import epoch_ms
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_key import StateKey

INITIAL_WAIT = timedelta(seconds=30)


class DeliveryWorker:
    def __init__(
        self,
        outbox: OutboxPublisher,
        source: DeliverySource,
        journal: DeliveryJournal,
        delivery: DeliverNotice,
        clock: Clock,
    ) -> None:
        self._outbox = outbox
        self._source = source
        self._journal = journal
        self._delivery = delivery
        self._clock = clock

    def process(
        self,
        key: StateKey,
        environment: FiscalEnvironment,
        revision: int,
        operation: DeliveryOperation,
    ) -> OutboxEffectOutcome:
        return self._outbox.apply_effect(
            key,
            environment,
            revision,
            lambda intent: self._prepare(intent, environment, operation),
            operation=operation,
        )

    def _prepare(
        self, intent: OutboxIntent, environment: FiscalEnvironment, operation: DeliveryOperation
    ) -> OutboxEffect:
        target = AdmissionTarget(intent.message.issuer_id, environment)
        progress = DocumentProgress(target, intent.message.resource_id, intent.revision)
        if operation in {DeliveryOperation.REDELIVERY, DeliveryOperation.CANCELLATION}:
            return self._prepare_client_delivery(intent, progress, operation)
        if self._source.header(progress) is None:
            stale_id = (
                f"authorized-rev{intent.revision}"
                if operation == DeliveryOperation.AUTHORIZED
                else f"initial-rev{intent.revision}"
            )
            stale = self._journal.restore(progress, stale_id)
            return self._delivery.remove_backlog(stale) if stale is not None else OutboxEffect()
        initial_id = f"initial-rev{intent.revision}"
        initial = self._journal.restore(progress, initial_id)
        followup = operation == DeliveryOperation.AUTHORIZED
        if followup and initial is not None and initial.authorized:
            return OutboxEffect()
        if followup and (
            initial is None or self._journal.recorded_after_deferrals(initial) is None
        ):
            return OutboxEffect(retry_at=epoch_ms(self._clock.now() + INITIAL_WAIT))
        request_id = f"authorized-rev{intent.revision}" if followup else initial_id
        restored = self._journal.restore(progress, request_id) if followup else initial
        notice = (
            restored
            if restored is not None and restored.attachments
            else self._source.load(
                progress, request_id, intent.message.intent_id, authorized=followup
            )
        )
        if notice is None or notice.intent_id != intent.message.intent_id:
            return OutboxEffect()
        if followup and initial is not None and initial.recipient is None:
            return OutboxEffect()
        return self._delivery.prepare(notice)

    def _prepare_client_delivery(
        self, intent: OutboxIntent, progress: DocumentProgress, operation: DeliveryOperation
    ) -> OutboxEffect:
        request = intent.delivery_request_id
        header = self._source.header(progress)
        if request is None or header is None:
            return OutboxEffect()
        if (
            operation is DeliveryOperation.CANCELLATION
            and header.attributes.get(CANCELLATION_STATE) != CancellationState.CONFIRMED
        ):
            return OutboxEffect()
        notice = self._journal.restore(progress, request)
        if notice is None or (not notice.attachments and operation is DeliveryOperation.REDELIVERY):
            notice = self._source.load(progress, request, intent.message.intent_id, authorized=True)
        if notice is None or notice.intent_id != intent.message.intent_id:
            return OutboxEffect()
        if operation is DeliveryOperation.CANCELLATION:
            notice = replace(notice, attachments=())
        return self._delivery.prepare(notice)
