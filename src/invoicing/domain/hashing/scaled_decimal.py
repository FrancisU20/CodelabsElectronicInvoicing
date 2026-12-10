import re
from dataclasses import dataclass
from decimal import Decimal

XSD_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")


@dataclass(frozen=True, slots=True)
class ScaledDecimal:
    text: str
    scale: int

    def canonical_text(self) -> str:
        if self.scale < 0 or not XSD_DECIMAL.fullmatch(self.text):
            raise ValueError("Invalid decimal input")
        amount = Decimal(self.text)
        exponent = amount.as_tuple().exponent
        if not isinstance(exponent, int) or exponent < -self.scale:
            raise ValueError("Decimal exceeds the permitted scale")
        if amount.is_zero():
            amount = amount.copy_abs()
        return format(amount, f".{self.scale}f")
