import json
from hashlib import sha256

from contract.activation import Activation
from contract.channel import Channel
from contract.provenance import Provenance
from invoicing.domain.hashing.canonical_json import JsonValue

MANIFEST_VERSION = 1
REPOSITORY = "FrancisU20/CodelabsElectronicInvoicing"
CONTRACT_FILE = "openapi.json"
MANIFEST_FILE = "manifest.json"


def build_manifest(
    content: bytes, provenance: Provenance, activation: Activation | None = None
) -> dict[str, JsonValue]:
    document = json.loads(content)
    return {
        "manifestVersion": MANIFEST_VERSION,
        "channel": Channel.PRODUCTION if activation else Channel.PREVIEW,
        "apiVersion": document["info"]["version"],
        "backend": {
            "repository": REPOSITORY,
            "ref": provenance.ref,
            "commit": provenance.commit,
            "runId": provenance.run_id,
        },
        "contract": {
            "file": CONTRACT_FILE,
            "openapi": document["openapi"],
            "sha256": sha256(content).hexdigest(),
            "bytes": len(content),
        },
        **(activation.fields() if activation else {}),
    }
