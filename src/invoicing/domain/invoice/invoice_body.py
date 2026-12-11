from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from itertools import groupby

from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.invoice.invoice_amount import amount, currency, optional_text, required_text
from invoicing.domain.invoice.invoice_line import InvoiceLine
from invoicing.domain.invoice.invoice_payment import InvoicePayment

ZERO = Decimal("0.00")


@dataclass(frozen=True)
class InvoiceBody:
    buyer_kind: str
    buyer_name: str
    buyer_id: str
    lines: tuple[InvoiceLine, ...]
    payments: tuple[InvoicePayment, ...]
    declared_total: Decimal
    vehicle_plate: str | None

    @classmethod
    def read(cls, payload: dict[str, JsonValue]) -> InvoiceBody:
        match payload:
            case {
                "tipoIdentificacionComprador": str(kind),
                "razonSocialComprador": str(name),
                "identificacionComprador": str(identifier),
                "detalles": list(lines),
                "pagos": list(payments),
                "total": str(total),
            } if lines and payments and re.fullmatch(r"0[4-8]", kind):
                invoice = cls(
                    kind,
                    required_text(name, 300),
                    required_text(identifier, 20),
                    tuple(map(InvoiceLine.read, lines)),
                    tuple(map(InvoicePayment.read, payments)),
                    amount(total),
                    optional_text(payload.get("placa"), 20),
                )
                if (
                    invoice.declared_total != invoice.total
                    or invoice.declared_total != invoice.paid
                ):
                    raise ValueError("Invoice total and payments do not match its lines")
                _ = invoice.discount
                return invoice
            case _:
                raise ValueError("Invalid invoice details")

    @cached_property
    def taxes(self) -> dict[tuple[str, str], tuple[Decimal, Decimal]]:
        rows = sorted(
            ((tax.code, tax.percentage_code), line.base, tax.total(line.base))
            for line in self.lines
            for tax in line.taxes
        )
        return {
            code: self._sum_tax(tuple(group))
            for code, group in groupby(rows, key=lambda row: row[0])
        }

    @staticmethod
    def _sum_tax(
        rows: tuple[tuple[tuple[str, str], Decimal, Decimal], ...],
    ) -> tuple[Decimal, Decimal]:
        return currency(sum((row[1] for row in rows), ZERO)), currency(
            sum((row[2] for row in rows), ZERO)
        )

    @property
    def subtotal(self) -> Decimal:
        return currency(sum((line.base for line in self.lines), ZERO))

    @property
    def discount(self) -> Decimal:
        return currency(sum((line.discount for line in self.lines), ZERO))

    @property
    def total(self) -> Decimal:
        return currency(self.subtotal + sum((tax[1] for tax in self.taxes.values()), ZERO))

    @property
    def paid(self) -> Decimal:
        return currency(sum((payment.total for payment in self.payments), ZERO))
