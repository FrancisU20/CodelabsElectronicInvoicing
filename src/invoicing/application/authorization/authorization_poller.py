import logging
from contextlib import ExitStack
from dataclasses import replace
from secrets import randbelow, randbits

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.correction_identity import CORRECTION_OWNER
from invoicing.application.admission.retention_window import terminal_fields
from invoicing.application.authorization.archived_authorization import ArchivedAuthorization
from invoicing.application.authorization.authorization_archive import AuthorizationArchive
from invoicing.application.authorization.authorization_schedule import AuthorizationSchedule
from invoicing.application.authorization.authorization_settings import (
    AUTHORIZATION_OPERATION,
    AUTHORIZE_OPERATION,
    NEXT_POLL,
    AuthorizationSettings,
)
from invoicing.application.authorization.authorization_state import AuthorizationState
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.application.dispatch.fiscal_rejection import rejection_fields
from invoicing.application.dispatch.rejection_monitor import correction_deadlines
from invoicing.application.dispatch.soap_limiter import SoapLimiter
from invoicing.application.document_effects import append_feed, enqueue_turn
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import epoch_ms
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.series.release_series_turn import ReleaseSeriesTurn
from invoicing.application.series.turn_receipt import TurnReceipt
from invoicing.application.stale_fiscal_generation import StaleFiscalGeneration
from invoicing.domain.dispatch.dispatch_lane import DispatchLane, lane_for
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.domain.ulid import ULID_ENTROPY_BITS, encode_ulid
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.authorization_decision import AuthorizationDecision
from invoicing.ports.services.authorization_reply_classifier import AuthorizationReplyClassifier
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_authorizer import SriAuthorizer
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.write_conflict import WriteConflict

LOGGER = logging.getLogger(__name__)
UNCLASSIFIED_AUTHORIZATION = "UnclassifiedAuthorization"
SLOT_RETRY_MS = 1000


class AuthorizationPoller:
    def __init__(
        self,
        store: StateStore,
        outbox: OutboxPublisher,
        objects: ObjectStore,
        authorizer: SriAuthorizer,
        *,
        classifier: AuthorizationReplyClassifier,
        limiter: SoapLimiter,
        release: ReleaseSeriesTurn,
        clock: Clock,
        observer: TransitionObserver,
        settings: AuthorizationSettings,
    ) -> None:
        self._store = store
        self._outbox = outbox
        self._objects = objects
        self._authorizer = authorizer
        self._classifier = classifier
        self._limiter = limiter
        self._release = release
        self._clock = clock
        self._observer = observer
        self._archive = AuthorizationArchive(objects, classifier)
        self._schedule = AuthorizationSchedule(store, settings, observer)

    def process(
        self,
        key: StateKey,
        environment: FiscalEnvironment,
        revision: int,
        *,
        lane: DispatchLane = DispatchLane.INTERACTIVE,
    ) -> OutboxEffectOutcome:
        try:
            with ExitStack() as leases:
                return self._outbox.apply_effect(
                    key,
                    environment,
                    revision,
                    lambda intent: self._prepare(
                        intent, AdmissionTarget(intent.message.issuer_id, environment), lane, leases
                    ),
                    operation=AUTHORIZATION_OPERATION,
                )
        except StaleFiscalGeneration:
            return OutboxEffectOutcome.IGNORED

    def _prepare(
        self, intent: OutboxIntent, target: AdmissionTarget, lane: DispatchLane, leases: ExitStack
    ) -> OutboxEffect:
        progress = DocumentProgress(target, intent.message.resource_id, intent.revision)
        state = AuthorizationState.load(self._store, progress, self._observer)
        if state is None:
            return OutboxEffect()
        if epoch_ms(self._clock.now()) < state.next_poll:
            return OutboxEffect(retry_at=state.next_poll)
        if state.document.status == FiscalStatus.SRI_RECEIVED:
            pending = self._mark_pending(state, intent)
            if pending is None:
                return self._retry()
            state = pending
        signed = state.signed.content(self._objects)
        existing = self._archive.read(state, signed)
        if existing is not None:
            return self._complete(state, existing)
        lane = lane_for(progress.identifier, lane)
        return self._query(state, signed, lane, leases)

    def _mark_pending(
        self, state: AuthorizationState, intent: OutboxIntent, *, recheck: bool = True
    ) -> AuthorizationState | None:
        status = FiscalStatus.apply(
            Transition(state.document.status, FiscalStatus.AUTH_PENDING), self._observer
        )
        change = StatePatch(
            state.header.key, StateChanges(assign={"fiscalStatus": status}), (state.condition(),)
        )
        try:
            self._store.transact(
                (
                    StateCheck(intent.key, (intent.condition(),)),
                    change,
                    *append_feed(self._store, state.document.progress, status, self._clock.now()),
                )
            )
        except (PreconditionFailed, WriteConflict):
            if recheck:
                return self._mark_pending(state, intent, recheck=False)
            return None
        return replace(state, document=replace(state.document, status=status))

    def _query(
        self, state: AuthorizationState, signed: bytes, lane: DispatchLane, leases: ExitStack
    ) -> OutboxEffect:
        now = self._clock.now()
        progress = state.document.progress
        permit = DispatchPermit(
            progress,
            encode_ulid(now, randbits(ULID_ENTROPY_BITS)),
            lane,
            AUTHORIZE_OPERATION,
            poll_due=state.next_poll,
        )
        lease = self._limiter.acquire(permit)
        if lease is None:
            return self._wait_for_permit(state, permit)
        leases.callback(self._limiter.release, permit, lease)
        environment = progress.target.environment
        response = self._authorizer.authorize(environment, state.access_key)
        decision = self._classifier.classify(environment, state.access_key, signed, response)
        recorded = self._clock.now()
        self._observe_decision(progress, decision)
        effect = (
            self._complete(state, self._archive.save(state, decision, signed, recorded))
            if decision.status is not None
            else self._schedule.defer(state, recorded)
        )
        healthy = None if decision.unclassified else response is not None
        circuit = self._limiter.prepare_result(permit, lease, recorded, healthy=healthy)
        return replace(effect, operations=(*effect.operations, *circuit))

    def _wait_for_permit(self, state: AuthorizationState, permit: DispatchPermit) -> OutboxEffect:
        retry = self._limiter.circuit_retry_at(permit)
        if retry is not None:
            return self._schedule.defer(state, self._clock.now(), blocked_until=retry)
        local = self._limiter.quota_retry_at(permit)
        if local is None:
            return self._retry()
        if state.document.status == FiscalStatus.RECONCILING:
            return self._schedule.defer(state, self._clock.now(), blocked_until=local)
        return OutboxEffect(retry_at=local)

    def _observe_decision(
        self, progress: DocumentProgress, decision: AuthorizationDecision
    ) -> None:
        if decision.ignored:
            LOGGER.info(
                "Ignored authorization entries from other revisions",
                extra={
                    "documentId": progress.identifier,
                    "revision": progress.revision,
                    "ignoredEntries": decision.ignored,
                },
            )
        if decision.unclassified:
            self._observer.increment(UNCLASSIFIED_AUTHORIZATION)

    def _complete(self, state: AuthorizationState, evidence: ArchivedAuthorization) -> OutboxEffect:
        release: tuple[StateOperation, ...] = ()
        if state.holds_turn:
            if state.attempt_id is None or state.turn_version is None:
                raise ValueError("Missing held turn identity")
            receipt = TurnReceipt(
                state.document.series,
                state.attempt_id,
                state.turn_version,
                ReceptionStatus.RECEIVED,
            )
            pending = self._release.prepare(receipt)
            if pending is None:
                return self._retry()
            release = pending
        status = FiscalStatus.apply(
            Transition(state.document.status, evidence.status), self._observer
        )
        now = self._clock.now()
        rejection = rejection_fields(status, state.header, evidence.rejection_codes, now)
        update = StatePatch(
            state.header.key,
            StateChanges(
                assign={
                    "fiscalStatus": status,
                    **evidence.fields(),
                    **rejection,
                    **terminal_fields(status, now),
                },
                remove=frozenset({NEXT_POLL, CORRECTION_OWNER}),
            ),
            (state.condition(),),
        )
        feed = append_feed(self._store, state.document.progress, status, now)
        delivery_operation = (
            DeliveryOperation.INITIAL
            if CORRECTION_OWNER in state.header.attributes
            else DeliveryOperation.AUTHORIZED
        )
        delivery = (
            (enqueue_turn(state.document.progress, now, operation=delivery_operation),)
            if status == FiscalStatus.AUTHORIZED
            else ()
        )
        deadlines = correction_deadlines(state.document.progress, state.header, rejection)
        return OutboxEffect((update, *release, *feed, *delivery, *deadlines))

    def _retry(self) -> OutboxEffect:
        return OutboxEffect(
            retry_at=epoch_ms(self._clock.now()) + SLOT_RETRY_MS + randbelow(SLOT_RETRY_MS)
        )
