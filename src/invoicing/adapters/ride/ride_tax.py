from dataclasses import dataclass

from lxml import etree


@dataclass(frozen=True, slots=True)
class RideTax:
    code: str | None
    category: str | None
    base: str | None
    amount: str | None
    rate: str | None

    @classmethod
    def read(cls, element: etree._Element) -> "RideTax":
        return cls(
            element.findtext("codigo"),
            element.findtext("codigoPorcentaje"),
            element.findtext("baseImponible"),
            element.findtext("valor"),
            element.findtext("tarifa"),
        )
