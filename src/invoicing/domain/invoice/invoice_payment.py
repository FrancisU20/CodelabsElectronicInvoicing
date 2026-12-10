from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.invoice.invoice_amount import amount, currency


@dataclass(frozen=True, slots=True)
class InvoicePayment:
    method: str
    total: Decimal

    @classmethod
    def read(cls, value: JsonValue) -> InvoicePayment:
        match value:
            case {"formaPago": str(method), "total": str(total)} if re.fullmatch(
                r"0[1-9]|1[0-9]|2[01]", method
            ):
                return cls(method, currency(amount(total)))
            case _:
                raise ValueError("Invalid invoice payment")
