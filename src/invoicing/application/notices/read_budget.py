from datetime import datetime
from decimal import Decimal
from re import MULTILINE, search

from invoicing.application.notices.alarm_notice import AlarmNotice
from invoicing.application.notices.alarm_urgency import AlarmUrgency
from invoicing.application.notices.read_alarm import ECUADOR

ACTION = "revisa qué servicio subió. Este aviso solo informa: AWS no apaga nada."
SEPARATORS = str.maketrans(",.", ".,")


def read_budget(message: str, timestamp: str) -> AlarmNotice:
    kind = _field(message, "Alert Type")
    limit = _amount(_field(message, "Budgeted Amount"))
    spent = _amount(_field(message, f"{kind} Amount"))
    title, happened, urgency = _describe(kind, spent, limit)
    return AlarmNotice(
        _field(message, "Budget Name"),
        title,
        happened,
        ACTION,
        urgency,
        datetime.fromisoformat(timestamp).astimezone(ECUADOR),
    )


def _describe(kind: str, spent: Decimal, limit: Decimal) -> tuple[str, str, AlarmUrgency]:
    current = f"la cuenta lleva {_money(spent)} este mes y el límite es {_money(limit)}."
    match kind:
        case "FORECASTED":
            return (
                "El gasto de AWS puede pasarse del límite",
                f"AWS prevé cerrar el mes en {_money(spent)} y el límite es {_money(limit)}.",
                AlarmUrgency.MEDIUM,
            )
        case "ACTUAL" if spent >= limit:
            return "El gasto de AWS llegó al límite del mes", current, AlarmUrgency.HIGH
        case "ACTUAL":
            return "El gasto de AWS se acerca al límite del mes", current, AlarmUrgency.MEDIUM
        case _:
            raise ValueError("Unexpected budget alert type")


def _field(message: str, name: str) -> str:
    found = search(rf"^\s*{name}:\s*(.+?)\s*$", message, MULTILINE)
    if found is None:
        raise ValueError(f"Budget message without {name}")
    return found.group(1)


def _amount(text: str) -> Decimal:
    return Decimal(text.removeprefix("$").replace(",", ""))


def _money(amount: Decimal) -> str:
    return f"${amount:,.2f}".translate(SEPARATORS)
