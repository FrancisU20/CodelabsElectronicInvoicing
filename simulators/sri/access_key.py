from dataclasses import dataclass
from re import fullmatch

SYNTHETIC_RUC_PREFIX = "00"
TEST_ENVIRONMENT = "1"


@dataclass(frozen=True, slots=True)
class AccessKey:
    value: str

    def __post_init__(self) -> None:
        if not fullmatch(r"[0-9]{49}", self.value) or not self.issuer.startswith(
            SYNTHETIC_RUC_PREFIX
        ):
            raise ValueError("Expected a synthetic access key")

    @property
    def issuer(self) -> str:
        return self.value[10:23]

    @property
    def environment(self) -> str:
        return self.value[23:24]

    @property
    def partition(self) -> str:
        return f"ISSUER#{self.issuer}"

    @property
    def scenario_key(self) -> str:
        return f"SCENARIO#{self.value[24:27]}-{self.value[27:30]}-{self.value[30:39]}"

    @property
    def receipt_key(self) -> str:
        return f"RECEIPT#{self.value}"
