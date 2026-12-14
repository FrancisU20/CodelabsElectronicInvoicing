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


def parse_fiscal_date(value: object) -> date:
    if not isinstance(value, str):
        raise ValueError("Missing fiscal date")
    parsed = datetime.strptime(value, "%d/%m/%Y").date()
    if parsed.strftime("%d/%m/%Y") != value:
        raise ValueError("Invalid fiscal date")
    return parsed
