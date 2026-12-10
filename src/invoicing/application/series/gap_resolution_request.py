from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from invoicing.application.series.gap_resolution import GapResolution
from invoicing.application.series.series_identity import MAX_SEQUENTIAL
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue

VOIDED_IN_ERP = "VOIDED_IN_ERP"
MAX_ERP_REFERENCE_LENGTH = 128


@dataclass(frozen=True, slots=True)
class GapResolutionRequest:
    identifier: str
    sequential: int
    resolution: GapResolution
    erp_reference: str | None = None

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", self.identifier):
            raise ValueError("Invalid gap resolution ID")
        if type(self.sequential) is not int or not 0 < self.sequential <= MAX_SEQUENTIAL:
            raise ValueError("Invalid gap sequential")
        if self.resolution == GapResolution.SKIP_AND_CONTINUE:
            reference = unicodedata.normalize("NFC", self.erp_reference or "")
            if not 0 < len(reference) <= MAX_ERP_REFERENCE_LENGTH or not re.fullmatch(
                r"[\w./:-]+", reference
            ):
                raise ValueError("Invalid opaque ERP reference")
            object.__setattr__(self, "erp_reference", reference)
        elif self.erp_reference is not None:
            raise ValueError("ERP reference is only valid for a skip")

    @classmethod
    def from_payload(cls, payload: JsonValue) -> GapResolutionRequest:
        match payload:
            case {
                "gapResolutionId": str(identifier),
                "sequential": int(sequential),
                "resolution": str(mode),
                **extra,
            }:
                resolution = GapResolution(mode)
                if resolution == GapResolution.TRANSMIT_OUT_OF_ORDER:
                    return cls(identifier, sequential, resolution)
                if resolution == GapResolution.SKIP_AND_CONTINUE:
                    match extra:
                        case {"cause": "VOIDED_IN_ERP", "erpReference": str(reference)} if (
                            len(extra) == 2
                        ):
                            return cls(identifier, sequential, resolution, reference)
                        case _:
                            raise ValueError("Missing ERP void evidence")
                if not extra:
                    return cls(identifier, sequential, resolution)
        raise ValueError("Invalid gap resolution")

    def payload(self) -> PayloadValue:
        return {
            "gapResolutionId": self.identifier,
            "sequential": self.sequential,
            "resolution": self.resolution,
            **(
                {"cause": VOIDED_IN_ERP, "erpReference": self.erp_reference}
                if self.erp_reference is not None
                else {}
            ),
        }
