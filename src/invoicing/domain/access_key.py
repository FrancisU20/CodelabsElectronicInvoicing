from dataclasses import dataclass
from datetime import date
from itertools import cycle

CHECKSUM_MODULUS = 11
CHECKSUM_WEIGHTS = (2, 3, 4, 5, 6, 7)
CHECKSUM_EXCEPTIONS = {10: 1, 11: 0}


@dataclass(frozen=True, slots=True)
class AccessKey:
    issue_date: date
    document_type: str
    issuer_tax_id: str
    fiscal_environment: str
    establishment: str
    emission_point: str
    sequential: str
    numeric_code: str
    emission_type: str

    @classmethod
    def decode(cls, value: str) -> "AccessKey":
        digits = _digits(value, 49)
        issued = date(int(digits[4:8]), int(digits[2:4]), int(digits[:2]))
        key = cls(
            issued,
            digits[8:10],
            digits[10:23],
            digits[23],
            digits[24:27],
            digits[27:30],
            digits[30:39],
            digits[39:47],
            digits[47],
        )
        if key.encode() != value:
            raise ValueError("Invalid access key checksum")
        return key

    def encode(self) -> str:
        components = (
            _digits(self.document_type, 2),
            _digits(self.issuer_tax_id, 13),
            _digits(self.fiscal_environment, 1),
            _digits(self.establishment, 3),
            _digits(self.emission_point, 3),
            _digits(self.sequential, 9),
            _digits(self.numeric_code, 8),
            _digits(self.emission_type, 1),
        )
        issued = self.issue_date
        base_key = f"{issued.day:02d}{issued.month:02d}{issued.year:04d}" + "".join(components)
        return f"{base_key}{_check_digit(base_key)}"


def _digits(value: str, width: int) -> str:
    if len(value) != width or not value.isascii() or not value.isdecimal():
        raise ValueError("Access key component must contain the expected number of ASCII digits")
    return value


def _check_digit(base_key: str) -> int:
    weighted_sum = sum(
        int(digit) * weight
        for digit, weight in zip(reversed(base_key), cycle(CHECKSUM_WEIGHTS), strict=False)
    )
    remainder = CHECKSUM_MODULUS - weighted_sum % CHECKSUM_MODULUS
    return CHECKSUM_EXCEPTIONS.get(remainder, remainder)
