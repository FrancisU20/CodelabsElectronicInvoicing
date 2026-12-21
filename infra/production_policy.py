from collections.abc import Sequence
from json import dumps
from sys import argv, stdin

from infra.certification_grants import Grant
from infra.production_execution import (
    foundation_access,
    foundation_identities,
    key_access,
    replication_limit,
)
from infra.production_keys import verified_keys
from infra.production_scope import REPLICA_LIMIT, ProductionScope
from infra.settings import Targets

IMPORT = "import"
INSTALLED = "installed"


def policies(targets: Targets, mode: str, receipts: Sequence[str]) -> dict[str, Grant]:
    if mode not in (IMPORT, INSTALLED):
        raise ValueError("Unexpected production foundation mode")
    scope = verified_keys(ProductionScope(targets), receipts, importing=mode == IMPORT)
    if mode == IMPORT:
        return {"ProductionKeyImport": key_access(scope, importing=True)}
    return {
        REPLICA_LIMIT: replication_limit(scope),
        "ProductionFoundation": foundation_access(scope),
        "ProductionIdentities": foundation_identities(scope),
    }


def main(arguments: Sequence[str]) -> None:
    if len(arguments) != 1 or stdin.isatty():
        raise SystemExit("Usage: python -m infra.production_policy <import|installed> < inventory")
    bundle = policies(Targets.from_environment(), arguments[0], stdin.read().splitlines())
    print(dumps(bundle, separators=(",", ":")))


if __name__ == "__main__":
    main(argv[1:])
