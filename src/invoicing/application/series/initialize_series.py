from invoicing.application.series.numbering_mode import MODE, NumberingMode
from invoicing.application.series.series_cut import SeriesCut
from invoicing.application.series.series_error import SeriesError
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.domain.document_family import DocumentFamily
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore


def initial_counter(series: SeriesIdentity, cut: SeriesCut, mode: NumberingMode) -> StateItem:
    if not isinstance(mode, NumberingMode) or (
        mode is NumberingMode.AUTOMATIC and series.document_type != DocumentFamily.INVOICE
    ):
        raise ValueError("Unsupported series numbering")
    evidence = cut.to_record()
    return StateItem(
        series.counter,
        {
            "nextToDispatch": cut.sequential + 1,
            "lastDispatchedDate": evidence["cutDate"],
            "turnVersion": 0,
            "frozen": False,
            "initializedFrom": evidence,
            **({MODE: mode} if mode is NumberingMode.AUTOMATIC else {}),
        },
    )


class InitializeSeries:
    def __init__(self, store: StateStore) -> None:
        self._store = store

    def execute(
        self,
        series: SeriesIdentity,
        cut: SeriesCut,
        *,
        mode: NumberingMode = NumberingMode.EXTERNAL,
    ) -> bool:
        evidence = cut.to_record()
        counter = initial_counter(series, cut, mode)
        absent = StateCondition(item_exists=False)
        writes: tuple[StatePut, ...] = (StatePut(counter, (absent,)),)
        if mode is NumberingMode.AUTOMATIC:
            marker = StateItem(series.numbering, {MODE: mode})
            writes = (*writes, StatePut(marker, (absent,)))
        try:
            self._store.transact(writes)
        except PreconditionFailed:
            existing = self._store.get_strong(series.counter)
            if (
                existing is not None
                and existing.attributes.get("initializedFrom") == evidence
                and NumberingMode.read(existing) is mode
            ):
                return False
            raise SeriesError(SeriesErrorCode.ALREADY_INITIALIZED) from None
        return True
