from dataclasses import dataclass

from lxml import etree


@dataclass(frozen=True, slots=True)
class RidePayment:
    code: str | None
    amount: str | None
    term: str | None
    unit: str | None

    @classmethod
    def read(cls, element: etree._Element) -> "RidePayment":
        return cls(
            element.findtext("formaPago"),
            element.findtext("total"),
            element.findtext("plazo"),
            element.findtext("unidadTiempo"),
        )
