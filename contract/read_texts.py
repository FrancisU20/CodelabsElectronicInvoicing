import json
from pathlib import Path

from contract.contract_error import ContractError
from contract.resolve_values import resolve_values
from invoicing.domain.hashing.canonical_json import JsonValue

TEXTS = Path(__file__).parent / "texts"


def read_texts(name: str) -> dict[str, JsonValue]:
    texts = resolve_values(json.loads((TEXTS / f"{name}.json").read_text("utf-8")))
    if not isinstance(texts, dict):
        raise ContractError(f"Invalid contract texts: {name}")
    return texts
