from argparse import ArgumentParser
from pathlib import Path

from contract.api_version import API_VERSION
from contract.build_contract import build_contract
from contract.build_manifest import build_manifest
from contract.channel import Channel
from contract.provenance import Provenance
from contract.serialize_document import serialize_document
from contract.write_bundle import write_bundle


def main() -> None:
    parser = ArgumentParser(description="Export the preview contract")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--run-id", required=True)
    options = parser.parse_args()
    content = serialize_document(build_contract(Channel.PREVIEW, API_VERSION))
    provenance = Provenance("refs/heads/dev", options.commit, options.run_id)
    write_bundle(options.output, content, build_manifest(content, provenance))


if __name__ == "__main__":
    main()
