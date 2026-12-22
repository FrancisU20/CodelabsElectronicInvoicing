from contract.describe_errors import SCHEMAS
from invoicing.domain.hashing.canonical_json import JsonValue


def select_schemas(paths: JsonValue, schemas: dict[str, JsonValue]) -> dict[str, JsonValue]:
    used = _collect(_references(paths), schemas, frozenset())
    return {name: schema for name, schema in schemas.items() if name in used}


def _collect(
    names: frozenset[str], schemas: dict[str, JsonValue], visited: frozenset[str]
) -> frozenset[str]:
    pending = names - visited
    if not pending:
        return visited
    found = frozenset[str]().union(*(_references(schemas[name]) for name in pending))
    return _collect(found, schemas, visited | pending)


def _references(node: JsonValue) -> frozenset[str]:
    match node:
        case {"$ref": str(reference)}:
            return frozenset({reference.removeprefix(SCHEMAS)})
        case dict():
            return frozenset[str]().union(*map(_references, node.values()))
        case list():
            return frozenset[str]().union(*map(_references, node))
        case _:
            return frozenset()
