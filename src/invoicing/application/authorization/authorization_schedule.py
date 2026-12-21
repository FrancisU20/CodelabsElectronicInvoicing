import logging
from datetime import datetime, timedelta
from functools import partial

from invoicing.application.authorization.authorization_settings import (
    ALERT_AT,
    ALERTED_AT,
    ESCALATE_AT,
    ESCALATED_AT,
    NEXT_POLL,
    QUERY_COUNT,
    AuthorizationSettings,
)
from invoicing.application.authorization.authorization_state import AuthorizationState
from invoicing.application.document_effects import append_feed
from invoicing.application.due_index import epoch_ms
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateStore

LOGGER = logging.getLogger(__name__)
MILLISECOND = timedelta(milliseconds=1)
RECONCILE_OVERDUE = "ReconcileOverdue"
RECONCILE_ESCALATED = "ReconcileEscalated"


class AuthorizationSchedule:
    def __init__(
        self, store: StateStore, settings: AuthorizationSettings, observer: TransitionObserver
    ) -> None:
        self._store = store
        self._settings = settings
        self._observer = observer

    def defer(
        self, state: AuthorizationState, now: datetime, *, blocked_until: int | None = None
    ) -> OutboxEffect:
        current = epoch_ms(now)
        alert_at = _integer(state, ALERT_AT, state.base + self._settings.alert_after // MILLISECOND)
        escalate_at = _integer(
            state, ESCALATE_AT, state.base + self._settings.escalate_after // MILLISECOND
        )
        queries = _integer(state, QUERY_COUNT, 0) + int(blocked_until is None)
        warn = ALERTED_AT not in state.header.attributes and current >= alert_at
        escalate = ESCALATED_AT not in state.header.attributes and current >= escalate_at
        deadline = blocked_until
        if deadline is None:
            escalated = escalate or ESCALATED_AT in state.header.attributes
            deadline = epoch_ms(now + self._settings.interval(queries, escalated))
        if ALERTED_AT not in state.header.attributes and not warn:
            deadline = min(deadline, alert_at)
        if ESCALATED_AT not in state.header.attributes and not escalate:
            deadline = min(deadline, escalate_at)
        markers = {
            **({ALERTED_AT: current} if warn else {}),
            **({ESCALATED_AT: current} if escalate else {}),
        }
        if blocked_until is not None and not markers:
            return OutboxEffect(retry_at=deadline)
        schedule: dict[str, int] = {
            NEXT_POLL: deadline,
            QUERY_COUNT: queries,
            ALERT_AT: alert_at,
            ESCALATE_AT: escalate_at,
            **markers,
        }
        return self._record(state, now, schedule, markers)

    def _record(
        self,
        state: AuthorizationState,
        now: datetime,
        schedule: dict[str, int],
        markers: dict[str, int],
    ) -> OutboxEffect:
        deadline = schedule[NEXT_POLL]
        queries = schedule[QUERY_COUNT]
        status = state.document.status
        if status != FiscalStatus.RECONCILING:
            status = FiscalStatus.apply(
                Transition(status, FiscalStatus.RECONCILING), self._observer
            )
        change = StatePatch(
            state.header.key,
            StateChanges(assign={"fiscalStatus": status, **schedule}),
            (state.condition(absent=frozenset(markers)),),
        )
        feed = (
            ()
            if status == state.document.status
            else append_feed(self._store, state.document.progress, status, now)
        )
        notify = partial(self._notify, state, markers, queries)
        return OutboxEffect((change, *feed), deadline, notify if markers else None)

    def _notify(self, state: AuthorizationState, markers: dict[str, int], queries: int) -> None:
        if ALERTED_AT in markers:
            self._observer.increment(RECONCILE_OVERDUE)
        if ESCALATED_AT not in markers:
            return
        self._observer.increment(RECONCILE_ESCALATED)
        progress = state.document.progress
        LOGGER.warning(
            "Authorization reconciliation escalated",
            extra={
                "documentId": progress.identifier,
                "fiscalEnvironment": progress.target.environment,
                "revision": progress.revision,
                "attemptId": state.attempt_id,
                "queryCount": queries,
            },
        )


def _integer(state: AuthorizationState, field: str, default: int) -> int:
    value = state.header.attributes.get(field, default)
    if type(value) is not int:
        raise ValueError("Invalid authorization schedule")
    return value
