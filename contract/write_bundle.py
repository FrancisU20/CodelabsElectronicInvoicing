from pathlib import Path

from contract.build_manifest import CONTRACT_FILE, MANIFEST_FILE
from contract.contract_error import ContractError
from contract.find_private_data import find_private_data
from contract.serialize_document import serialize_document
from invoicing.domain.hashing.canonical_json import JsonValue


def write_bundle(output: Path, content: bytes, manifest: dict[str, JsonValue]) -> None:
    private = find_private_data(content)
    if private:
        raise ContractError(f"The contract contains {', '.join(private)}")
    output.mkdir(parents=True, exist_ok=True)
    (output / CONTRACT_FILE).write_bytes(content)
    (output / MANIFEST_FILE).write_bytes(serialize_document(manifest))
