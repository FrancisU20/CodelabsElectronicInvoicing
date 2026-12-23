from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.invoice.invoice_amount import amount, currency

VAT = "2"
RATE_DIGITS = 4


@dataclass(frozen=True, slots=True)
class InvoiceTax:
    code: str
    percentage_code: str
    rate: Decimal

    @classmethod
    def read(cls, value: JsonValue) -> InvoiceTax:
        match value:
            case {
                "codigo": str(code),
                "codigoPorcentaje": str(percentage),
                "tarifa": str(rate),
            } if code in {VAT, "3", "5"} and re.fullmatch(r"[0-9]{1,4}", percentage):
                return cls(code, percentage, amount(rate, RATE_DIGITS))
            case _:
                raise ValueError("Invalid invoice tax")

    @property
    def tariff_key(self) -> str:
        return f"{self.percentage_code}#{self.rate.normalize():f}"

    def total(self, base: Decimal) -> Decimal:
        return currency(base * self.rate / 100)
