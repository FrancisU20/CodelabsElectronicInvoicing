from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.invoice.invoice_amount import amount, currency, optional_text, required_text
from invoicing.domain.invoice.invoice_tax import InvoiceTax


@dataclass(frozen=True, slots=True)
class InvoiceLine:
    code: str
    description: str
    quantity: Decimal
    price: Decimal
    discount: Decimal
    taxes: tuple[InvoiceTax, ...]
    auxiliary_code: str | None

    @classmethod
    def read(cls, value: JsonValue) -> InvoiceLine:
        if not isinstance(value, dict):
            raise ValueError("Invalid invoice item")
        match value:
            case {
                "codigoPrincipal": str(code),
                "descripcion": str(description),
                "cantidad": str(quantity),
                "precioUnitario": str(price),
                "descuento": str(discount),
                "impuestos": list(taxes),
            } if taxes:
                parsed = cls(
                    required_text(code, 25),
                    required_text(description, 300),
                    amount(quantity, 18),
                    amount(price, 18),
                    currency(amount(discount)),
                    tuple(map(InvoiceTax.read, taxes)),
                    optional_text(value.get("codigoAuxiliar"), 25),
                )
                groups = {(tax.code, tax.percentage_code) for tax in parsed.taxes}
                if not parsed.quantity or parsed.base < 0 or len(groups) != len(parsed.taxes):
                    raise ValueError("Invalid invoice line totals")
                amount(format(parsed.base, ".2f"))
                return parsed
            case _:
                raise ValueError("Invalid invoice item")

    @property
    def base(self) -> Decimal:
        return currency(self.quantity * self.price - self.discount)
