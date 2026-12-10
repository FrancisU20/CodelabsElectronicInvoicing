from invoicing.application.series.series_cut import SeriesCut
from invoicing.application.series.series_error import SeriesError
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore


class InitializeSeries:
    def __init__(self, store: StateStore) -> None:
        self._store = store

    def execute(self, series: SeriesIdentity, cut: SeriesCut) -> bool:
        evidence = cut.to_record()
        counter = StateItem(
            series.counter,
            {
                "nextToDispatch": cut.sequential + 1,
                "lastDispatchedDate": evidence["cutDate"],
                "turnVersion": 0,
                "frozen": False,
                "initializedFrom": evidence,
            },
        )
        try:
            self._store.transact((StatePut(counter, (StateCondition(item_exists=False),)),))
        except PreconditionFailed:
            existing = self._store.get_strong(series.counter)
            if existing is not None and existing.attributes.get("initializedFrom") == evidence:
                return False
            raise SeriesError(SeriesErrorCode.ALREADY_INITIALIZED) from None
        return True
