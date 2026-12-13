from dataclasses import dataclass

from lxml import etree

from invoicing.adapters.ride.ride_line import RideLine
from invoicing.adapters.ride.ride_payment import RidePayment
from invoicing.adapters.ride.ride_tax import RideTax


@dataclass(frozen=True, slots=True)
class RideFiscalData:
    lines: tuple[RideLine, ...]
    taxes: tuple[RideTax, ...]
    line_taxes: tuple[RideTax, ...]
    payments: tuple[RidePayment, ...]
    subtotal: str
    discount: str
    tip: str
    currency: str
    total: str

    @classmethod
    def read(cls, root: etree._Element, invoice: etree._Element) -> "RideFiscalData":
        lines = tuple(map(RideLine.read, root.findall("detalles/detalle")))
        if not lines:
            raise ValueError("Invoice RIDE requires line items")
        return cls(
            lines,
            tuple(map(RideTax.read, invoice.findall("totalConImpuestos/totalImpuesto"))),
            tuple(map(RideTax.read, root.findall("detalles/detalle/impuestos/impuesto"))),
            tuple(map(RidePayment.read, invoice.findall("pagos/pago"))),
            invoice.findtext("totalSinImpuestos", ""),
            invoice.findtext("totalDescuento", ""),
            invoice.findtext("propina", ""),
            invoice.findtext("moneda", ""),
            invoice.findtext("importeTotal") or invoice.findtext("valorModificacion") or "",
        )
