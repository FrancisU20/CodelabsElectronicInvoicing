from dataclasses import replace
from datetime import datetime

from invoicing.application.document_effects import ABSENT
from invoicing.application.series.gap_resolution_context import GapResolutionContext
from invoicing.application.series.series_error import SeriesError
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.domain.states.gap_resolution_state import GapResolutionState
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore

PREPARATION_FIELD = "preparationState"


class GapResolutionLedger:
    def __init__(self, store: StateStore, observer: TransitionObserver) -> None:
        self._store = store
        self._observer = observer

    def read(self, key: StateKey, digest: str) -> StateItem | None:
        entry = self._store.get_strong(key)
        if entry is not None and entry.attributes.get("payloadHash") != digest:
            raise SeriesError(SeriesErrorCode.BUSINESS_KEY_CONFLICT)
        return entry

    @staticmethod
    def is_recorded(entry: StateItem | None) -> bool:
        return entry is not None and PREPARATION_FIELD not in entry.attributes

    def reserve_skip(
        self, context: GapResolutionContext, existing: StateItem | None
    ) -> GapResolutionContext:
        if existing is not None:
            client_id, at = existing.attributes.get("clientId"), existing.attributes.get("at")
            if not isinstance(client_id, str) or not isinstance(at, str):
                raise ValueError("Incomplete gap resolution preparation")
            return replace(context, client_id=client_id, at=datetime.fromisoformat(at))
        record = self._item(context)
        pending = StateItem(
            record.key, {**record.attributes, PREPARATION_FIELD: GapResolutionState.PREPARING}
        )
        counter = context.counter
        self._store.transact(
            (
                StateCheck(counter.key, (counter.gap_condition(),)),
                StatePut(pending, (ABSENT,)),
            )
        )
        return context

    def record(self, context: GapResolutionContext, *, prepared: bool = False) -> StatePut:
        if not prepared:
            return StatePut(self._item(context), (ABSENT,))
        GapResolutionState.apply(
            Transition(GapResolutionState.PREPARING, GapResolutionState.RECORDED), self._observer
        )
        owns_preparation = StateCondition(
            equal={PREPARATION_FIELD: GapResolutionState.PREPARING, "payloadHash": context.digest}
        )
        return StatePut(self._item(context), (owns_preparation,))

    @staticmethod
    def _item(context: GapResolutionContext) -> StateItem:
        return StateItem(
            context.key,
            {
                "resolution": context.request.resolution,
                "sequential": context.request.sequential,
                "payloadHash": context.digest,
                "clientId": context.client_id,
                "at": context.at.isoformat(),
            },
        )
