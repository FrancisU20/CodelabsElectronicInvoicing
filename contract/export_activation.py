import json
from argparse import ArgumentParser, Namespace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from contract.activation import Activation
from contract.api_version import API_VERSION
from contract.build_contract import build_contract
from contract.build_manifest import CONTRACT_FILE, build_manifest
from contract.channel import Channel
from contract.provenance import Provenance
from contract.serialize_document import serialize_document
from contract.verify_deployment import verify_deployment
from contract.write_bundle import write_bundle


def _options() -> Namespace:
    parser = ArgumentParser(description="Export a production contract activation")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--sequence", type=int, required=True)
    parser.add_argument("--build-run-id", required=True)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--assembly", type=Path, required=True)
    parser.add_argument("--restored", type=Path)
    parser.add_argument("--rollback-of", type=int)
    options = parser.parse_args()
    if (options.restored is None) != (options.rollback_of is None):
        parser.error("A rollback requires --restored and --rollback-of")
    return options


def main() -> None:
    options = _options()
    content = (
        (options.restored / CONTRACT_FILE).read_bytes()
        if options.restored
        else serialize_document(build_contract(Channel.PRODUCTION, API_VERSION))
    )
    verify_deployment(json.loads(content), json.loads(options.template.read_bytes()))
    activation = Activation(
        options.sequence,
        options.build_run_id,
        sha256(options.assembly.read_bytes()).hexdigest(),
        datetime.now(UTC).isoformat(timespec="seconds"),
        options.rollback_of,
    )
    provenance = Provenance("refs/heads/master", options.commit, options.run_id)
    write_bundle(options.output, content, build_manifest(content, provenance, activation))


if __name__ == "__main__":
    main()
