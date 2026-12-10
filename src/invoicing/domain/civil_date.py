from datetime import date, datetime
from enum import StrEnum
from zoneinfo import ZoneInfo


class EstablishmentZone(StrEnum):
    GUAYAQUIL = "America/Guayaquil"
    GALAPAGOS = "Pacific/Galapagos"


def civil_date(instant: datetime, zone: EstablishmentZone) -> date:
    if instant.utcoffset() is None:
        raise ValueError("Civil date requires a timezone-aware instant")
    return instant.astimezone(ZoneInfo(zone)).date()
