from datetime import date

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.document_effects import enqueue_turn
from invoicing.application.series.grant_state import GrantState
from invoicing.application.series.series_counter import SeriesCounter
from invoicing.application.series.series_number import indexed_document
from invoicing.application.series.turn_receipt import TurnReceipt
from invoicing.domain.states.series_turn_state import SeriesTurnState
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation, StateStore

IN_FLIGHT_FIELDS = frozenset(
    {
        "inFlightSeq",
        "inFlightAttemptId",
        "inFlightDocumentId",
        "inFlightKind",
        "inFlightRevision",
    }
)


class ReleaseSeriesTurn:
    def __init__(self, store: StateStore, clock: Clock, observer: TransitionObserver) -> None:
        self._store = store
        self._clock = clock
        self._observer = observer

    def execute(self, receipt: TurnReceipt) -> bool:
        operations = self.prepare(receipt)
        if operations is None:
            return False
        try:
            self._store.transact(operations)
        except PreconditionFailed:
            return False
        return True

    def prepare(self, receipt: TurnReceipt) -> tuple[StateOperation, ...] | None:
        if not receipt.advances_series:
            return None
        stored = self._store.get_strong(receipt.series.counter)
        if stored is None:
            return None
        counter = SeriesCounter.read(stored)
        if (
            counter.frozen
            or counter.version != receipt.turn_version
            or counter.attempt_id != receipt.attempt_id
            or counter.document_id is None
        ):
            return None
        header = self._store.get_strong(document_header_key(counter.document_id))
        if counter.grant_reason is not None:
            if header is None or header.attributes.get("revision") != counter.granted_revision:
                return None
            return self._release_grant(counter, receipt)
        issue_date = header.attributes.get("issueDate") if header is not None else None
        if not isinstance(issue_date, str):
            raise ValueError("Held turn has no issue date")
        next_number = counter.next_number + 1
        transition = self._release(counter, date.fromisoformat(issue_date), next_number)
        next_document = indexed_document(self._store, receipt.series, next_number)
        wake = () if next_document is None else (enqueue_turn(next_document, self._clock.now()),)
        return transition, *wake

    def _release_grant(
        self, counter: SeriesCounter, receipt: TurnReceipt
    ) -> tuple[StateOperation, ...] | None:
        if counter.in_flight is None or counter.granted_revision is None:
            return None
        destination = (
            SeriesTurnState.GAP_OPEN if counter.open_gap is not None else SeriesTurnState.IDLE
        )
        SeriesTurnState.apply(Transition(counter.status, destination), self._observer)
        done = GrantState.apply(Transition(GrantState.HELD, GrantState.DONE), self._observer)
        grant = StatePatch(
            receipt.series.grant(counter.in_flight, counter.granted_revision),
            StateChanges(assign={"state": done, "result": receipt.outcome}),
            (
                StateCondition(
                    equal={
                        "state": GrantState.HELD,
                        "documentId": counter.document_id,
                        "revision": counter.granted_revision,
                        "reason": counter.grant_reason,
                    }
                ),
            ),
        )
        transition = StatePatch(
            counter.key,
            StateChanges(assign={"turnVersion": counter.version + 1}, remove=IN_FLIGHT_FIELDS),
            (counter.held_condition(),),
        )
        following = indexed_document(self._store, receipt.series, counter.next_number)
        wake = () if following is None else (enqueue_turn(following, self._clock.now()),)
        return transition, grant, *wake

    def _release(self, counter: SeriesCounter, issue_date: date, next_number: int) -> StatePatch:
        SeriesTurnState.apply(Transition(counter.status, SeriesTurnState.IDLE), self._observer)
        last_date = max(counter.last_date or issue_date, issue_date)
        return StatePatch(
            counter.key,
            StateChanges(
                assign={
                    "nextToDispatch": next_number,
                    "lastDispatchedDate": last_date.isoformat(),
                    "turnVersion": counter.version + 1,
                },
                remove=IN_FLIGHT_FIELDS,
            ),
            (counter.held_condition(),),
        )
