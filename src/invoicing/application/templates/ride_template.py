from dataclasses import dataclass
from re import fullmatch

RIDE_FOOTER_MAX_LENGTH = 500


@dataclass(frozen=True, slots=True)
class RideTemplate:
    accent: str
    footer: str

    def __post_init__(self) -> None:
        if (
            not fullmatch(r"#[0-9a-fA-F]{6}", self.accent)
            or len(self.footer) > RIDE_FOOTER_MAX_LENGTH
        ):
            raise ValueError("Invalid RIDE template style")
