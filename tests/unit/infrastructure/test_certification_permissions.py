from fnmatch import fnmatchcase
from json import dumps
from pathlib import Path
from re import fullmatch

import pytest
from aws_cdk import App, Stack
from aws_cdk.assertions import Template

from infra import certification_policy
from infra.certification_grants import Grant
from infra.certification_policy import access, policies
from infra.certification_scope import (
    READER,
    READER_LIMIT,
    REPLICA_LIMIT,
    REPLICATION,
    WORKER_LIMIT,
    CertificationScope,
)
from infra.certification_statement import CertificationStatement
from infra.settings import Targets

pytestmark = pytest.mark.arch("§1.1 §1.2")


@pytest.fixture
def scope(monkeypatch: pytest.MonkeyPatch) -> CertificationScope:
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    return CertificationScope(Targets.from_environment())


def _grants(policy: Grant, action: str) -> list[CertificationStatement]:
    statements = policy["Statement"]
    return [grant for grant in statements if action in grant["Action"]]


def test_deployment_cannot_cross_the_certification_boundary(scope: CertificationScope) -> None:
    bundle = policies(scope, "abcdefghij")
    assert "production" not in dumps(bundle)
    assert scope.targets.production_key_arn not in dumps(bundle)
    statements = [grant for policy in bundle.values() for grant in policy["Statement"]]
    assert all("Condition" in grant for grant in statements if "*" in grant["Resource"])
    actions = {action for grant in statements for action in grant["Action"]}
    assert all(fullmatch("[a-z0-9-]+:[A-Za-z0-9]+", action) for action in actions)
    assert not actions.intersection(
        {
            "iam:PutRolePermissionsBoundary",
            "iam:DeleteRolePermissionsBoundary",
            "iam:AttachRolePolicy",
            "kms:ScheduleKeyDeletion",
            "sqs:PurgeQueue",
            "iam:CreateUser",
            "iam:CreateServiceLinkedRole",
        }
    )
    (mapping,) = _grants(bundle["CertificationProcessing"], "lambda:CreateEventSourceMapping")
    assert mapping["Condition"] == {
        "ArnLike": {
            "lambda:FunctionArn": scope.regional("lambda", "function:invoicing-certification-*")
        }
    }


def test_roles_require_their_own_boundary_and_limited_delegation(
    scope: CertificationScope, infrastructure: App, certification_foundation: Template
) -> None:
    stack = infrastructure.node.find_child("ProdStage").node.find_child(
        "invoicing-certification-stage2"
    )
    assert isinstance(stack, Stack)
    stage = Template.from_stack(stack)
    stage.resource_count_is("AWS::ApiGatewayV2::Api", 1)
    assert not any(
        stage.find_resources(f"AWS::ApiGatewayV2::{resource}")
        for resource in ("Route", "Authorizer", "Integration", "Stage")
    )
    roles = [
        role["Properties"]
        for template in (stage, certification_foundation)
        for role in template.find_resources("AWS::IAM::Role").values()
    ]
    grants = policies(scope, None)["CertificationIdentities"]
    assert len(roles) == 19
    assert all(
        _matches_role(scope, grants, role["RoleName"], role["PermissionsBoundary"])
        for role in roles
    )
    assert not _grants(grants, "iam:PutRolePermissionsBoundary")
    assert all(
        READER not in resource
        for grant in _grants(grants, "iam:PassRole")
        for resource in grant["Resource"]
    )


def _matches_role(scope: CertificationScope, grants: Grant, name: str, boundary: str) -> bool:
    expected = {READER: READER_LIMIT, REPLICATION: REPLICA_LIMIT}.get(name, WORKER_LIMIT)
    resource = scope.identity(f"role/{name}")
    assert boundary.endswith(f"policy/{expected}")
    assert all(
        [grant["Condition"] for grant in _grants(grants, action) if resource in grant["Resource"]]
        == [{"ArnEquals": {"iam:PermissionsBoundary": scope.identity(f"policy/{expected}")}}]
        for action in ("iam:CreateRole", "iam:PutRolePolicy")
    )
    service = "s3" if name == REPLICATION else "lambda"
    delegation = [
        grant["Condition"]
        for grant in _grants(grants, "iam:PassRole")
        if resource in grant["Resource"]
    ]
    return delegation == (
        []
        if name == READER
        else [{"StringEquals": {"iam:PassedToService": f"{service}.amazonaws.com"}}]
    )


def test_only_verified_api_can_receive_child_routes(scope: CertificationScope) -> None:
    route = "abcdefghij"

    def permits(api_id: str | None, destination: str) -> bool:
        path = f"arn:aws:apigateway:{scope.region}::/apis/{destination}/routes"
        return any(
            fnmatchcase(path, pattern)
            for grant in _grants(access(scope, api_id), "apigateway:POST")
            for pattern in grant["Resource"]
        )

    initial = access(scope, None)
    (parent,) = _grants(initial, "apigateway:GET")
    assert "apigateway:Resource/ApiName" not in dumps(parent)
    assert not _grants(initial, "logs:PutResourcePolicy")
    (delivery,) = _grants(access(scope, route), "logs:PutResourcePolicy")
    assert delivery["Condition"]["StringEquals"]["aws:CalledViaLast"] == "apigateway.amazonaws.com"
    assert not permits(None, route)
    assert permits(route, route)
    assert not permits(route, "otherapi12")
    with pytest.raises(ValueError, match="physical"):
        access(scope, "*")


def test_deployed_api_stops_before_discovery_for_wrong_identity(
    scope: CertificationScope, monkeypatch: pytest.MonkeyPatch
) -> None:
    def wrong_identity(target: CertificationScope, operation: list[str]) -> str:
        assert operation[:2] == ["sts", "get-caller-identity"]
        return target.targets.dev_account

    monkeypatch.setattr(certification_policy, "_read", wrong_identity)
    with pytest.raises(ValueError, match="Unexpected certification account"):
        certification_policy.deployed_api(scope)
