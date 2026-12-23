from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from itertools import groupby

from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.invoice.invoice_amount import amount, currency, optional_text, required_text
from invoicing.domain.invoice.invoice_line import InvoiceLine
from invoicing.domain.invoice.invoice_payment import InvoicePayment

PARTY_FIELDS = {
    DocumentFamily.PURCHASE_SETTLEMENT: (
        "tipoIdentificacionProveedor",
        "razonSocialProveedor",
        "identificacionProveedor",
    )
}
BUYER_FIELDS = ("tipoIdentificacionComprador", "razonSocialComprador", "identificacionComprador")
ADDRESS_FIELDS = {
    DocumentFamily.INVOICE: "direccionComprador",
    DocumentFamily.PURCHASE_SETTLEMENT: "direccionProveedor",
}
ADDRESS_LIMIT = 300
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
    address: str | None = None

    @classmethod
    def read(
        cls, payload: dict[str, JsonValue], family: DocumentFamily = DocumentFamily.INVOICE
    ) -> InvoiceBody:
        kind_field, name_field, identifier_field = PARTY_FIELDS.get(family, BUYER_FIELDS)
        party = payload.get(kind_field), payload.get(name_field), payload.get(identifier_field)
        match party, payload:
            case (str(kind), str(name), str(identifier)), {
                "detalles": list(lines),
                "total": str(total),
            } if lines and re.fullmatch(r"0[4-8]", kind):
                invoice = cls(
                    kind,
                    required_text(name, 300),
                    required_text(identifier, 20),
                    tuple(map(InvoiceLine.read, lines)),
                    _payments(payload, family),
                    amount(total),
                    optional_text(payload.get("placa"), 20),
                    _address(payload, family),
                )
                if invoice.declared_total != invoice.total or (
                    family is not DocumentFamily.CREDIT_NOTE
                    and invoice.declared_total != invoice.paid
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


def _address(payload: dict[str, JsonValue], family: DocumentFamily) -> str | None:
    field = ADDRESS_FIELDS.get(family)
    return None if field is None else optional_text(payload.get(field), ADDRESS_LIMIT)


def _payments(payload: dict[str, JsonValue], family: DocumentFamily) -> tuple[InvoicePayment, ...]:
    if family is DocumentFamily.CREDIT_NOTE:
        if "pagos" in payload:
            raise ValueError("A credit note does not contain payments")
        return ()
    payments = payload.get("pagos")
    if not isinstance(payments, list) or not payments:
        raise ValueError("Invalid invoice payments")
    return tuple(map(InvoicePayment.read, payments))
