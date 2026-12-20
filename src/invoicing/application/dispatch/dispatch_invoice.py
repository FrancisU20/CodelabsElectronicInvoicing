from dataclasses import replace
from json import dumps
from logging import getLogger
from secrets import randbelow

from invoicing.application.dispatch.attempt_journal import AttemptJournal
from invoicing.application.dispatch.attempt_state import AttemptState
from invoicing.application.dispatch.dispatch_completion import DispatchCompletion
from invoicing.application.dispatch.dispatch_context import DispatchContext
from invoicing.application.dispatch.dispatch_deferral_reason import DispatchDeferralReason
from invoicing.application.dispatch.dispatch_state import (
    DispatchState,
    held_turn,
    start_header,
    wait_attempt,
)
from invoicing.application.dispatch.soap_limiter import SoapLimiter
from invoicing.application.document_effects import append_feed
from invoicing.application.due_index import epoch_ms
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.series.series_document import SeriesDocument
from invoicing.domain.dispatch.attempt_phase import AttemptPhase
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_receiver import SriReceiver
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.services.transport_failure import TransportFailure
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict

AFTER_WAITING_SLOT = FaultPoint("dispatch.after_waiting_slot")
AFTER_SENDING = FaultPoint("dispatch.after_sending")
AFTER_RECEIPT = FaultPoint("dispatch.after_receipt")
SLOT_RETRY_BASE_MS = 1000
LOGGER = getLogger(__name__)


class DispatchInvoice:
    def __init__(
        self,
        store: StateStore,
        journal: AttemptJournal,
        limiter: SoapLimiter,
        receiver: SriReceiver,
        *,
        completion: DispatchCompletion,
        clock: Clock,
        observer: TransitionObserver,
        faults: FaultInjector,
    ) -> None:
        self._store = store
        self._state = DispatchState(store, observer)
        self._journal = journal
        self._limiter = limiter
        self._receiver = receiver
        self._completion = completion
        self._clock = clock
        self._observer = observer
        self._faults = faults

    def prepare(self, document: SeriesDocument, lane: DispatchLane) -> OutboxEffect:
        context = self._state.context(document, lane)
        if context is None:
            return self._retry(DispatchDeferralReason.CONTEXT)
        if document.status == FiscalStatus.SIGNED:
            if not self._register(context):
                return self._retry(DispatchDeferralReason.REGISTER)
            submitting = replace(document, status=FiscalStatus.SUBMITTING)
            context = self._state.context(submitting, lane)
            if context is None:
                return self._retry(DispatchDeferralReason.CONTEXT)
        state = self._state.attempt(context.attempt.permit)
        if state is None:
            return self._retry(DispatchDeferralReason.ATTEMPT)
        result = self._journal.result(context.attempt)
        if result is not None:
            confirmed = self._state.attempt(context.attempt.permit)
            if confirmed is None or confirmed.lease is None:
                return self._retry(DispatchDeferralReason.ATTEMPT)
            return self._observe_deferral(
                self._completion.prepare(context, result, confirmed.lease),
                DispatchDeferralReason.NOT_BEFORE,
            )
        now_ms = epoch_ms(self._clock.now())
        if state.phase == AttemptPhase.SENDING:
            return self._recover_sending(context, state, now_ms)
        if state.not_before > now_ms:
            return self._observe_deferral(
                OutboxEffect(retry_at=state.not_before), DispatchDeferralReason.NOT_BEFORE
            )
        return self._send(context)

    def _register(self, context: DispatchContext) -> bool:
        attempt = context.attempt
        now = self._clock.now()
        status = FiscalStatus.apply(
            Transition(attempt.document.status, FiscalStatus.SUBMITTING), self._observer
        )
        self._journal.request(attempt, now)
        try:
            self._store.transact(
                (
                    held_turn(context),
                    start_header(attempt, status),
                    wait_attempt(attempt, epoch_ms(now)),
                    *append_feed(self._store, attempt.document.progress, status, now),
                )
            )
        except (PreconditionFailed, WriteConflict):
            return False
        self._faults.hit(AFTER_WAITING_SLOT)
        return True

    def _send(self, context: DispatchContext) -> OutboxEffect:
        attempt = context.attempt
        self._journal.verify_request(attempt)
        signed = self._journal.signed_bytes(attempt)
        lease = self._limiter.acquire(attempt.permit, held=held_turn(context))
        if lease is None:
            retry = self._limiter.retry_at(attempt.permit)
            if retry is None:
                return self._retry(DispatchDeferralReason.SLOT)
            return self._observe_deferral(OutboxEffect(retry_at=retry), DispatchDeferralReason.SLOT)
        self._faults.hit(AFTER_SENDING)
        outcome = self._receiver.receive(attempt.document.progress.target.environment, signed)
        self._faults.hit(AFTER_RECEIPT)
        result = self._journal.record_result(attempt, outcome, self._clock.now())
        return self._observe_deferral(
            self._completion.prepare(context, result, lease), DispatchDeferralReason.NOT_BEFORE
        )

    def _recover_sending(
        self, context: DispatchContext, state: AttemptState, now: int
    ) -> OutboxEffect:
        if state.lease is None:
            raise ValueError("Sending attempt has no lease")
        if now < state.lease.until:
            return self._observe_deferral(
                OutboxEffect(retry_at=state.lease.until), DispatchDeferralReason.NOT_BEFORE
            )
        uncertain = SriReception(
            ReceptionStatus.UNCERTAIN, transport_failure=TransportFailure.SEND_LEASE_EXPIRED
        )
        result = self._journal.record_result(context.attempt, uncertain, self._clock.now())
        return self._observe_deferral(
            self._completion.prepare(context, result, state.lease),
            DispatchDeferralReason.NOT_BEFORE,
        )

    def _retry(self, reason: DispatchDeferralReason) -> OutboxEffect:
        delay = SLOT_RETRY_BASE_MS + randbelow(SLOT_RETRY_BASE_MS)
        effect = OutboxEffect(retry_at=epoch_ms(self._clock.now()) + delay)
        return self._observe_deferral(effect, reason)

    def _observe_deferral(
        self, effect: OutboxEffect, reason: DispatchDeferralReason
    ) -> OutboxEffect:
        if effect.retry_at is not None:
            LOGGER.warning(
                "%s",
                dumps(
                    {
                        "event": "dispatch_deferred",
                        "reason": reason.value,
                        "delayMs": max(0, effect.retry_at - epoch_ms(self._clock.now())),
                    }
                ),
            )
        return effect
