from dataclasses import dataclass

from lxml import etree


@dataclass(frozen=True, slots=True)
class RideLine:
    code: str
    description: str
    quantity: str
    unit_price: str
    discount: str
    subtotal: str

    @classmethod
    def read(cls, element: etree._Element) -> "RideLine":
        return cls(
            element.findtext("codigoPrincipal") or element.findtext("codigoInterno") or "",
            element.findtext("descripcion", ""),
            element.findtext("cantidad", ""),
            element.findtext("precioUnitario", ""),
            element.findtext("descuento", ""),
            element.findtext("precioTotalSinImpuesto", ""),
        )

    @property
    def amounts(self) -> tuple[str, str, str, str]:
        return self.quantity, self.unit_price, self.discount, self.subtotal
