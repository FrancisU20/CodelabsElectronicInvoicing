from contract.code_values import CODE_VALUES
from invoicing.domain.hashing.canonical_json import JsonValue


def resolve_values(node: JsonValue) -> JsonValue:
    match node:
        case {"$code": str(name)}:
            return CODE_VALUES[name]
        case dict():
            return {key: resolve_values(value) for key, value in node.items()}
        case list():
            return [resolve_values(value) for value in node]
        case _:
            return node
