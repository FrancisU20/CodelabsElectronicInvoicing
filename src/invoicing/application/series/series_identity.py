from __future__ import annotations

import re
from dataclasses import dataclass

from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_key import StateKey

MAX_SEQUENTIAL = 999_999_999


@dataclass(frozen=True, slots=True)
class SeriesIdentity:
    environment: FiscalEnvironment
    ruc: str
    establishment: str
    point: str
    document_type: str

    def __post_init__(self) -> None:
        if not re.fullmatch(
            r"[0-9]{13}#[0-9]{3}#[0-9]{3}#[0-9]{2}",
            "#".join((self.ruc, self.establishment, self.point, self.document_type)),
        ):
            raise ValueError("Invalid fiscal series")

    @property
    def partition(self) -> str:
        return "#".join(
            (
                "SERIES",
                self.environment,
                self.ruc,
                self.establishment,
                self.point,
                self.document_type,
            )
        )

    @property
    def counter(self) -> StateKey:
        return StateKey(self.partition, "COUNTER")

    @property
    def numbering(self) -> StateKey:
        return StateKey(self.partition, "NUMBERING")

    def number(self, sequential: int) -> StateKey:
        return StateKey(self.partition, f"NUMBER#{sequential:09d}")

    def grant(self, sequential: int, revision: int) -> StateKey:
        return StateKey(self.partition, f"GRANT#{sequential:09d}#rev-{revision}")

    def claim(self, sequential: int) -> str:
        suffix = self.partition.removeprefix("SERIES#").replace("#", "/")
        return f"claim/{suffix}/{sequential:09d}"

    @classmethod
    def read(cls, partition: str) -> SeriesIdentity:
        match partition.split("#"):
            case ["SERIES", environment, ruc, establishment, point, document_type]:
                return cls(FiscalEnvironment(environment), ruc, establishment, point, document_type)
            case _:
                raise ValueError("Invalid series partition")
