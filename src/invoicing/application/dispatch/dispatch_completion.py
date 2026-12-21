from dataclasses import replace
from datetime import datetime, timedelta

from invoicing.application.authorization.authorization_settings import (
    ALERT_AT,
    AUTHORIZATION_OPERATION,
    BASE,
    ESCALATE_AT,
    HELD,
    NEXT_POLL,
    AuthorizationSettings,
)
from invoicing.application.dispatch.attempt_journal import AttemptJournal
from invoicing.application.dispatch.attempt_result import AttemptResult
from invoicing.application.dispatch.dispatch_context import DispatchContext
from invoicing.application.dispatch.dispatch_settings import R1_DELAY
from invoicing.application.dispatch.dispatch_state import attempt_header, held_turn, wait_attempt
from invoicing.application.dispatch.fiscal_rejection import rejection_fields
from invoicing.application.dispatch.rejection_monitor import correction_deadlines
from invoicing.application.dispatch.slot_lease import SlotLease
from invoicing.application.dispatch.soap_limiter import SoapLimiter
from invoicing.application.document_effects import append_feed, enqueue_turn
from invoicing.application.due_index import epoch_ms
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.series.release_series_turn import ReleaseSeriesTurn
from invoicing.application.series.turn_receipt import TurnReceipt
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.domain.ulid import derive_ulid
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation, StateStore

UNCLASSIFIED_RETURN_METRIC = "UnclassifiedReturn"
RECEIPT_RETRY = timedelta(seconds=1)


class DispatchCompletion:
    def __init__(
        self,
        store: StateStore,
        journal: AttemptJournal,
        limiter: SoapLimiter,
        release: ReleaseSeriesTurn,
        *,
        clock: Clock,
        observer: TransitionObserver,
        authorization: AuthorizationSettings | None = None,
    ) -> None:
        self._store = store
        self._journal = journal
        self._limiter = limiter
        self._release = release
        self._clock = clock
        self._observer = observer
        self._authorization = authorization or AuthorizationSettings()

    def prepare(
        self, context: DispatchContext, result: AttemptResult, lease: SlotLease | None
    ) -> OutboxEffect:
        now = self._clock.now()
        effect = (
            self._retry_attempt(context, result, now)
            if result.outcome == ReceptionStatus.PRE_SEND_FAILURE
            else self._finish_attempt(context, result, now)
        )
        if not effect.operations:
            return effect
        permit = context.attempt.permit
        if lease is None:
            return effect
        circuit = self._limiter.prepare_result(
            permit, lease, result.recorded_at, healthy=result.service_healthy
        )
        return replace(
            effect,
            operations=(*effect.operations, *circuit),
            after_commit=lambda: self._limiter.release(permit, lease),
        )

    def _retry_attempt(
        self, context: DispatchContext, result: AttemptResult, now: datetime
    ) -> OutboxEffect:
        old = context.attempt
        counter = context.counter
        allowed = epoch_ms(result.recorded_at + R1_DELAY)
        next_id = derive_ulid(result.recorded_at, f"R1#{old.permit.attempt_id}")
        successor = replace(
            old,
            permit=replace(old.permit, attempt_id=next_id),
            turn_version=counter.version + 1,
        )
        status = FiscalStatus.apply(
            Transition(
                old.document.status, FiscalStatus.SUBMITTING, TransitionCause.R1_WITH_NEW_ATTEMPT
            ),
            self._observer,
        )
        self._journal.request(successor, now)
        renewed = StatePatch(
            counter.key,
            StateChanges(
                assign={
                    "inFlightAttemptId": next_id,
                    "turnVersion": successor.turn_version,
                }
            ),
            (counter.held_condition(),),
        )
        return OutboxEffect(
            (
                renewed,
                attempt_header(old, status, currentAttemptId=next_id),
                wait_attempt(successor, allowed),
            ),
            max(allowed, epoch_ms(now)),
        )

    def _finish_attempt(
        self, context: DispatchContext, result: AttemptResult, now: datetime
    ) -> OutboxEffect:
        attempt = context.attempt
        status = FiscalStatus.apply(
            Transition(attempt.document.status, result.fiscal_status), self._observer
        )
        receipt = TurnReceipt(
            attempt.document.series,
            attempt.permit.attempt_id,
            attempt.turn_version,
            result.outcome,
            classified_return=result.returned or result.key_processing,
        )
        header = (
            attempt.document.progress.current_header(self._store)
            if status == FiscalStatus.RETURNED
            else None
        )
        changes = rejection_fields(status, header, result.rejection_codes, result.recorded_at)
        deadlines = correction_deadlines(attempt.document.progress, header, changes)
        if receipt.advances_series:
            advance = self._release.prepare(receipt)
            if advance is None:
                return OutboxEffect(retry_at=epoch_ms(now + RECEIPT_RETRY))
        else:
            if result.unclassified:
                self._observer.increment(UNCLASSIFIED_RETURN_METRIC)
            advance = (held_turn(context),)
        authorization: tuple[StateOperation, ...] = ()
        if status in {FiscalStatus.RECONCILING, FiscalStatus.SRI_RECEIVED}:
            reconciling = status == FiscalStatus.RECONCILING
            base = self._journal.verify_request(attempt) if reconciling else result.recorded_at
            due = result.recorded_at + self._authorization.first
            changes = {
                BASE: epoch_ms(base),
                HELD: not receipt.advances_series,
                NEXT_POLL: epoch_ms(due),
            }
            if reconciling:
                changes.update(
                    {
                        ALERT_AT: epoch_ms(base + self._authorization.alert_after),
                        ESCALATE_AT: epoch_ms(base + self._authorization.escalate_after),
                    }
                )
            authorization = (
                enqueue_turn(attempt.document.progress, due, operation=AUTHORIZATION_OPERATION),
            )
        return OutboxEffect(
            (
                attempt_header(attempt, status, **changes),
                *authorization,
                *advance,
                *deadlines,
                *append_feed(self._store, attempt.document.progress, status, now),
            )
        )
