from invoicing.application.restore.series_inventory import RECONCILED_RUN
from invoicing.application.series.initialize_series import initial_counter
from invoicing.application.series.numbering_mode import MODE, NumberingMode
from invoicing.application.series.series_cut import SeriesCut
from invoicing.application.series.series_error import SeriesError
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict

AUTHORIZATION = "changeAuthorization"
USE_FIELDS = frozenset({"inFlightSeq", "openGap", RECONCILED_RUN})


class ChangeSeriesNumbering:
    def __init__(self, store: StateStore) -> None:
        self._store = store

    def execute(
        self, series: SeriesIdentity, cut: SeriesCut, mode: NumberingMode, authorization: str
    ) -> bool:
        if not authorization.strip():
            raise ValueError("Missing numbering change authorization")
        target = initial_counter(series, cut, mode)
        marker = StateItem(series.numbering, {MODE: mode, AUTHORIZATION: authorization})
        counter = self._store.get_strong(series.counter)
        previous = self._store.get_strong(series.numbering)
        source = (
            NumberingMode.EXTERNAL if mode is NumberingMode.AUTOMATIC else NumberingMode.AUTOMATIC
        )
        following = series.number(cut.sequential + 1)
        converted = counter == target and previous == marker
        convertible = counter == initial_counter(series, cut, source) and _changeable(
            previous, source
        )
        if self._store.get_strong(following) or not (converted or convertible):
            raise SeriesError(SeriesErrorCode.NUMBERING_LOCKED)
        if converted:
            return False
        try:
            self._store.transact(
                (
                    StatePut(target, (_unused(cut, source),)),
                    StatePut(marker, (_unchanged(previous),)),
                )
            )
        except (PreconditionFailed, WriteConflict):
            raise SeriesError(SeriesErrorCode.NUMBERING_LOCKED) from None
        if self._store.get_strong(following):
            raise SeriesError(SeriesErrorCode.NUMBERING_REVIEW_REQUIRED)
        return True


def _changeable(marker: StateItem | None, source: NumberingMode) -> bool:
    if marker is None:
        return source is NumberingMode.EXTERNAL
    return NumberingMode.read(marker) is source and (
        source is NumberingMode.AUTOMATIC or AUTHORIZATION in marker.attributes
    )


def _unused(cut: SeriesCut, source: NumberingMode) -> StateCondition:
    automatic = source is NumberingMode.AUTOMATIC
    return StateCondition(
        equal={
            "nextToDispatch": cut.sequential + 1,
            "turnVersion": 0,
            "frozen": False,
            **({MODE: source} if automatic else {}),
        },
        absent=USE_FIELDS if automatic else USE_FIELDS | {MODE},
    )


def _unchanged(marker: StateItem | None) -> StateCondition:
    if marker is None:
        return StateCondition(item_exists=False)
    authorization = marker.attributes.get(AUTHORIZATION)
    equal = {MODE: NumberingMode.read(marker)}
    if not isinstance(authorization, str):
        return StateCondition(equal={**equal}, absent=frozenset({AUTHORIZATION}))
    return StateCondition(equal={**equal, AUTHORIZATION: authorization})
