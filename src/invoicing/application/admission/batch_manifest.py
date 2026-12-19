from collections.abc import Iterable
from dataclasses import dataclass

from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue


@dataclass(frozen=True, slots=True)
class BatchManifest:
    rows: Iterable[PayloadValue]
    reference: dict[str, JsonValue]
