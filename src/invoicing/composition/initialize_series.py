from datetime import date
from platform import machine, python_version
from zoneinfo import ZoneInfo

from invoicing.application.series.change_series_numbering import ChangeSeriesNumbering
from invoicing.application.series.initialize_series import InitializeSeries
from invoicing.application.series.numbering_mode import MODE, NumberingMode
from invoicing.application.series.series_cut import SeriesCut
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.state.state_store import StateStore

CHANGE_FIELDS = frozenset({"operation", MODE, "authorization"})


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    runtime = Runtime()
    if runtime.dev and event == {"operation": "runtime_check"}:
        zone = ZoneInfo("Pacific/Galapagos")
        return {"python": python_version(), "architecture": machine(), "zone": zone.key}
    match event:
        case {
            "seriesKey": str(series_key),
            "cutSequential": int(sequential),
            "cutEvidence": str(evidence),
            "cutDate": issue_date,
            **options,
        } if type(sequential) is int and (issue_date is None or isinstance(issue_date, str)):
            series = SeriesIdentity.read(series_key)
            if series.environment != runtime.environment:
                raise ValueError("Series is outside configured environment")
            if runtime.dev and not series.ruc.startswith("00"):
                raise ValueError("Synthetic series required in dev")
            cut = SeriesCut(
                sequential, None if issue_date is None else date.fromisoformat(issue_date), evidence
            )
            return _apply(runtime.store, series, cut, options)
        case _:
            raise ValueError("Invalid series cut")


def _apply(
    store: StateStore, series: SeriesIdentity, cut: SeriesCut, options: dict[object, object]
) -> dict[str, JsonValue]:
    match options:
        case {
            "operation": "change_numbering",
            "numberingMode": str(mode),
            "authorization": str(authorization),
        } if options.keys() == CHANGE_FIELDS:
            change = ChangeSeriesNumbering(store)
            return {"changed": change.execute(series, cut, NumberingMode(mode), authorization)}
        case _ if options.keys() <= {MODE}:
            mode = str(options.get(MODE, NumberingMode.EXTERNAL))
            created = InitializeSeries(store).execute(series, cut, mode=NumberingMode(mode))
            return {"initialized": created}
        case _:
            raise ValueError("Invalid series operation")
