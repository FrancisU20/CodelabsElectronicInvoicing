from dataclasses import dataclass

from invoicing.application.restore.erp_entry import ErpEntry
from invoicing.application.series.series_cut import SeriesCut
from invoicing.application.series.series_identity import SeriesIdentity


@dataclass(frozen=True, slots=True)
class ErpSeries:
    series: SeriesIdentity
    cut: SeriesCut
    entries: tuple[ErpEntry, ...]
