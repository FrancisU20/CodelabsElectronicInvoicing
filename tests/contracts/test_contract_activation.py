import json
from hashlib import sha256

import pytest

from contract.activation import Activation
from contract.build_manifest import build_manifest
from contract.contract_error import ContractError
from contract.is_accepted import is_accepted
from contract.is_later_version import is_later_version
from contract.provenance import Provenance
from contract.public_operations import PUBLIC_OPERATIONS
from contract.serialize_document import serialize_document
from contract.verify_deployment import verify_deployment
from infra.pilot_api import API_ROUTES
from invoicing.domain.hashing.canonical_json import JsonValue
from tests.contracts.public_contract import document

CONTENT = serialize_document(document())
PROVENANCE = Provenance("refs/heads/master", "a" * 40, "1")


def _template(*routes: str) -> dict[str, JsonValue]:
    return {
        "Resources": {
            f"Route{position}": {
                "Type": "AWS::ApiGatewayV2::Route",
                "Properties": {"RouteKey": route, "AuthorizationScopes": [API_ROUTES[route]]},
            }
            for position, route in enumerate(routes)
        }
    }


def test_deployment_must_serve_every_published_operation() -> None:
    routes = [entry.route for entry in PUBLIC_OPERATIONS.values()]
    verify_deployment(document(), _template(*routes))
    with pytest.raises(ContractError, match="POST /v1/issuers/{issuerId}/invoices"):
        verify_deployment(document(), _template(*routes[1:]))


def test_manifest_describes_the_exact_content() -> None:
    preview = build_manifest(CONTENT, PROVENANCE)
    assert preview["contract"] == {
        "file": "openapi.json",
        "openapi": "3.1.1",
        "sha256": sha256(CONTENT).hexdigest(),
        "bytes": len(CONTENT),
    }
    assert preview["channel"] == "preview" and "deployment" not in preview


def test_rollback_manifest_names_the_restored_activation() -> None:
    activation = Activation(4, "7", "b" * 64, "2026-12-22T00:00:00+00:00", rollback_of=2)
    manifest = json.loads(serialize_document(build_manifest(CONTENT, PROVENANCE, activation)))
    assert manifest["channel"] == "production"
    assert (manifest["activationKind"], manifest["rollbackOf"]) == ("rollback", 2)


def test_decision_accepts_only_its_own_contract() -> None:
    decision: JsonValue = {
        "contractSha256": sha256(CONTENT).hexdigest(),
        "reason": "Approved change",
        "decidedAt": "2026-12-22",
    }
    assert is_accepted(CONTENT, decision)
    assert not is_accepted(CONTENT + b" ", decision)
    assert not is_accepted(CONTENT, None)


@pytest.mark.parametrize(
    ("candidate", "breaking", "expected"),
    [
        ("1.2.0", False, False),
        ("1.10.0", False, True),
        ("1.1.9", False, False),
        ("1.10.0", True, False),
        ("2.0.0", True, True),
    ],
)
def test_changed_content_needs_a_later_version(
    candidate: str, breaking: bool, expected: bool
) -> None:
    assert is_later_version(candidate, "1.2.0", breaking=breaking) == expected
