from dataclasses import replace
from datetime import datetime, timedelta

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.document_effects import append_feed, enqueue_turn
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import epoch_ms
from invoicing.application.series.gap_resolution import GapResolution
from invoicing.application.series.gap_resolution_context import GapResolutionContext
from invoicing.application.series.gap_resolution_ledger import GapResolutionLedger
from invoicing.application.series.gap_resolution_request import VOIDED_IN_ERP, GapResolutionRequest
from invoicing.application.series.series_claims import VOIDED, SeriesClaims
from invoicing.application.series.series_counter import SeriesCounter
from invoicing.application.series.series_document import SeriesDocument
from invoicing.application.series.series_error import SeriesError
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.application.series.series_number import indexed_document
from invoicing.application.series.series_turns import GAP_FIELDS, ORDER_HOLD_MAX
from invoicing.application.series.series_updates import hold_document
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.hashing.payload_hash import payload_hash
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.series_turn_state import SeriesTurnState
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.write_conflict import WriteConflict

GAP_OPERATION = "GAP_RESOLUTION"


class ResolveSeriesGap:
    def __init__(
        self,
        store: StateStore,
        claims: SeriesClaims,
        clock: Clock,
        observer: TransitionObserver,
        *,
        hold: timedelta = ORDER_HOLD_MAX,
    ) -> None:
        if hold <= timedelta():
            raise ValueError("Order hold must be positive")
        self._store = store
        self._claims = claims
        self._ledger = GapResolutionLedger(store, observer)
        self._clock = clock
        self._observer = observer
        self._hold = hold

    def execute(
        self, scope: AdmissionScope, series: SeriesIdentity, request: GapResolutionRequest
    ) -> bool:
        if series.environment != scope.environment or series.ruc != scope.issuer_ruc:
            raise SeriesError(SeriesErrorCode.GAP_NOT_OPEN)
        if request.resolution == GapResolution.TRANSMIT_OUT_OF_ORDER:
            raise SeriesError(SeriesErrorCode.RESOLUTION_NOT_ENABLED)
        key = StateKey(series.partition, f"GAPRES#{request.identifier}")
        digest = payload_hash(GAP_OPERATION, scope.environment, scope.issuer_id, request.payload())
        existing = self._ledger.read(key, digest)
        if self._ledger.is_recorded(existing):
            return True
        counter = self._open_counter(series, request.sequential)
        waiting = self._waiting_document(scope, series, counter)
        context = GapResolutionContext(
            request, counter, waiting, key, digest, scope.client_id, self._clock.now()
        )
        try:
            if request.resolution == GapResolution.WAIT:
                self._store.transact(self._wait(context))
            else:
                prepared = self._ledger.reserve_skip(context, existing)
                self._store.transact(self._skip(prepared))
        except (PreconditionFailed, WriteConflict):
            if self._ledger.is_recorded(self._ledger.read(key, digest)):
                return True
            self._open_counter(series, request.sequential)
            raise WriteConflict("Gap resolution raced with another update") from None
        return False

    def _open_counter(self, series: SeriesIdentity, sequential: int) -> SeriesCounter:
        stored = self._store.get_strong(series.counter)
        if stored is None:
            raise SeriesError(SeriesErrorCode.GAP_NOT_OPEN)
        counter = SeriesCounter.read(stored)
        if (
            counter.frozen
            or counter.status != SeriesTurnState.GAP_OPEN
            or counter.open_gap != sequential
        ):
            raise SeriesError(SeriesErrorCode.GAP_NOT_OPEN)
        return counter

    def _waiting_document(
        self, scope: AdmissionScope, series: SeriesIdentity, counter: SeriesCounter
    ) -> SeriesDocument:
        identifier = counter.gap_document
        if identifier is None:
            raise SeriesError(SeriesErrorCode.GAP_NOT_OPEN)
        header = self._store.get_strong(document_header_key(identifier))
        revision = header.attributes.get("revision") if header is not None else None
        if header is None or type(revision) is not int:
            raise SeriesError(SeriesErrorCode.GAP_NOT_OPEN)
        waiting = SeriesDocument.read(header, DocumentProgress(scope.target, identifier, revision))
        if waiting is None or waiting.series != series:
            raise SeriesError(SeriesErrorCode.GAP_NOT_OPEN)
        return waiting

    def _wait(self, context: GapResolutionContext) -> tuple[StateOperation, ...]:
        counter = context.counter
        return (
            StateCheck(counter.key, (counter.gap_condition(),)),
            self._ledger.record(context),
            hold_document(
                context.waiting,
                epoch_ms(context.at + self._hold),
                self._observer,
                cause=TransitionCause.WAIT,
            ),
            *(
                append_feed(
                    self._store, context.waiting.progress, FiscalStatus.ORDER_HOLD, context.at
                )
                if context.waiting.status != FiscalStatus.ORDER_HOLD
                else ()
            ),
        )

    def _skip(self, context: GapResolutionContext) -> tuple[StateOperation, ...]:
        counter, request = context.counter, context.request
        SeriesTurnState.apply(
            Transition(counter.status, SeriesTurnState.IDLE, TransitionCause.SKIP_GAP),
            self._observer,
        )
        recorded = self._void_number(context)
        next_number = request.sequential + 1
        waiting = context.waiting
        next_document = (
            waiting.progress
            if waiting.sequential == next_number
            else indexed_document(self._store, waiting.series, next_number) or waiting.progress
        )
        return (
            StatePatch(
                counter.key,
                StateChanges(
                    assign={
                        "nextToDispatch": next_number,
                        "turnVersion": counter.version + 1,
                    },
                    remove=GAP_FIELDS,
                ),
                (counter.gap_condition(),),
            ),
            self._ledger.record(recorded, prepared=True),
            enqueue_turn(next_document, context.at),
        )

    def _void_number(self, context: GapResolutionContext) -> GapResolutionContext:
        request = context.request
        evidence: dict[str, JsonValue] = {
            "outcome": VOIDED,
            "gapResolutionId": request.identifier,
            "cause": VOIDED_IN_ERP,
            "erpReference": request.erp_reference,
        }
        key = context.waiting.series.claim(request.sequential)
        claim = self._claims.reserve(
            key, {**evidence, "clientId": context.client_id, "at": context.at.isoformat()}
        )
        client, at = claim.get("clientId"), claim.get("at")
        if (
            not isinstance(client, str)
            or not isinstance(at, str)
            or any(claim.get(field) != value for field, value in evidence.items())
        ):
            raise SeriesError(SeriesErrorCode.GAP_NOT_OPEN)
        return replace(context, client_id=client, at=datetime.fromisoformat(at))
