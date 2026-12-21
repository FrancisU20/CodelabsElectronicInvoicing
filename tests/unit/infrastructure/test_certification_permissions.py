from dataclasses import replace
from fnmatch import fnmatchcase
from json import dumps
from pathlib import Path
from re import fullmatch

import pytest
from aws_cdk import Stack
from aws_cdk.assertions import Template

from infra import certification_policy
from infra.certification_grants import Grant
from infra.certification_policy import access, policies
from infra.certification_scope import (
    FUNCTIONS,
    READER,
    READER_LIMIT,
    REPLICA_LIMIT,
    REPLICATION,
    WORKER_LIMIT,
    CertificationScope,
)
from infra.certification_statement import CertificationStatement
from infra.settings import Targets
from infra.stage2_settings import MANAGED_CERTIFICATION_CLIENT
from tests.unit.infrastructure.simulation_app import create_simulation_app

pytestmark = pytest.mark.arch("§1.1 §1.2")


@pytest.fixture
def scope(monkeypatch: pytest.MonkeyPatch) -> CertificationScope:
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    return CertificationScope(
        Targets.from_environment(),
        "00000000-0000-4000-8000-000000000001",
        "00000000-0000-4000-8000-000000000002",
    )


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


@pytest.mark.parametrize("active", [False, True])
def test_roles_require_their_own_boundary_and_limited_delegation(
    scope: CertificationScope, active: bool
) -> None:
    settings = scope.targets.stage2
    if active:
        settings = replace(settings, certification_audiences=(MANAGED_CERTIFICATION_CLIENT,))
    infrastructure = create_simulation_app(replace(scope.targets, stage2=settings))
    foundation = infrastructure.node.find_child("ProdStage").node.find_child(
        "invoicing-certification-foundation"
    )
    assert isinstance(foundation, Stack)
    certification_foundation = Template.from_stack(foundation)
    stack = infrastructure.node.find_child("ProdStage").node.find_child(
        "invoicing-certification-stage2"
    )
    assert isinstance(stack, Stack)
    stage = Template.from_stack(stack)
    stage.resource_count_is("AWS::ApiGatewayV2::Api", 1)
    if active:
        stage.resource_count_is("AWS::ApiGatewayV2::Route", 8)
    if not active:
        assert not any(
            stage.find_resources(f"AWS::ApiGatewayV2::{resource}")
            for resource in ("Route", "Authorizer", "Integration", "Stage")
        )
    _check_coverage(stage, certification_foundation)
    _check_rule_scope(scope, stage)

    roles = [
        role["Properties"]
        for template in (stage, certification_foundation)
        for role in template.find_resources("AWS::IAM::Role").values()
    ]
    grants = policies(scope, None)["CertificationIdentities"]
    assert len(roles) == 19
    assert {role["RoleName"] for role in roles} == {*FUNCTIONS, READER, REPLICATION}
    assert not any(role.get("ManagedPolicyArns") for role in roles)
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
        for action in (
            "iam:CreateRole",
            "iam:PutRolePolicy",
            "iam:DeleteRolePolicy",
            "iam:DeleteRole",
            "iam:UpdateAssumeRolePolicy",
        )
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


def _check_coverage(stage: Template, foundation: Template) -> None:
    templates = (stage, foundation)
    assert not any(
        policy["Properties"].get("Roles")
        for template in templates
        for policy in template.find_resources("AWS::IAM::ManagedPolicy").values()
    )
    keys = foundation.find_resources("AWS::KMS::Key")
    assert len(keys) == 2 and all(
        {"Key": "InvoicingScope", "Value": "invoicing-certification"} in key["Properties"]["Tags"]
        for key in keys.values()
    )
    assert not any(
        parameter["Type"].startswith("AWS::SSM::")
        and parameter.get("Default") != "/cdk-bootstrap/hnb659fds/version"
        for template in templates
        for parameter in template.to_json().get("Parameters", {}).values()
    )
    supported = {kind for kinds in RESOURCE_TYPES.values() for kind in kinds}
    assert {
        resource["Type"]
        for template in templates
        for resource in template.to_json()["Resources"].values()
    } <= supported


RESOURCE_TYPES = {
    "CertificationAccess": {
        "AWS::ApiGatewayV2::Api",
        "AWS::ApiGatewayV2::Authorizer",
        "AWS::ApiGatewayV2::Route",
        "AWS::ApiGatewayV2::Integration",
        "AWS::ApiGatewayV2::Stage",
        "AWS::Cognito::UserPool",
        "AWS::Cognito::UserPoolClient",
        "AWS::Cognito::UserPoolDomain",
        "AWS::Cognito::UserPoolResourceServer",
        "AWS::Logs::LogGroup",
    },
    "CertificationIdentities": {"AWS::IAM::ManagedPolicy", "AWS::IAM::Policy", "AWS::IAM::Role"},
    "CertificationFoundation": {
        "AWS::KMS::Key",
        "AWS::DynamoDB::Table",
        "AWS::S3::Bucket",
        "AWS::S3::BucketPolicy",
    },
    "CertificationProcessing": {
        "AWS::Lambda::EventInvokeConfig",
        "AWS::Lambda::EventSourceMapping",
        "AWS::Lambda::Function",
        "AWS::Lambda::Permission",
        "AWS::CloudWatch::Alarm",
        "AWS::Events::Rule",
        "AWS::SNS::Subscription",
        "AWS::SNS::Topic",
        "AWS::SNS::TopicPolicy",
        "AWS::SQS::Queue",
        "AWS::SQS::QueuePolicy",
    },
}


def test_imported_keys_restrict_each_role_to_its_purpose(
    scope: CertificationScope, monkeypatch: pytest.MonkeyPatch
) -> None:
    def inventory(target: CertificationScope, operation: list[str]) -> str:
        if operation[0] == "sts":
            return target.account
        assert operation[3] == "invoicing-certification-foundation"
        return (
            f"CertificateKeyF39219A0\t{scope.certificate_key_id}\n"
            f"DataKey17AFBB84\t{scope.data_key_id}"
        )

    monkeypatch.setattr(certification_policy, "_read", inventory)
    receipts = [scope.key(), scope.key(certificate=True)]
    verified = certification_policy.imported_keys(CertificationScope(scope.targets), receipts)
    bundle = policies(verified, None)
    foundation = bundle["CertificationFoundation"]
    assert not _grants(foundation, "kms:CreateKey")
    assert not _grants(foundation, "kms:TagResource")
    assert not _grants(foundation, "kms:PutKeyPolicy")
    (metadata,) = _grants(foundation, "kms:DescribeKey")
    assert metadata["Resource"] == receipts
    assert metadata["Condition"] == {
        "StringEquals": {"aws:ResourceTag/InvoicingScope": "invoicing-certification"}
    }
    assert _grants(bundle[WORKER_LIMIT], "kms:Decrypt")[0]["Resource"] == [scope.key()]
    assert _grants(bundle[READER_LIMIT], "kms:Decrypt")[0]["Resource"] == [
        scope.key(certificate=True)
    ]
    assert {
        path
        for grant in _grants(bundle[REPLICA_LIMIT], "kms:Decrypt")
        for path in grant["Resource"]
    } == {scope.key(), scope.targets.certification_key_arn}


@pytest.mark.parametrize("identifier", ["", "*", "00000000-0000-4000-8000-000000000001"])
def test_invalid_or_reused_key_cannot_generate_permissions(
    scope: CertificationScope, identifier: str
) -> None:
    with pytest.raises(ValueError):
        policies(replace(scope, certificate_key_id=identifier), None)


def test_swapped_key_receipts_cannot_authorize_the_stack(
    scope: CertificationScope, monkeypatch: pytest.MonkeyPatch
) -> None:
    inventory = iter(
        [
            scope.account,
            f"DataKey17AFBB84 {scope.data_key_id}\n"
            f"CertificateKeyF39219A0 {scope.certificate_key_id}",
        ]
    )
    monkeypatch.setattr(certification_policy, "_read", lambda *_arguments: next(inventory))
    with pytest.raises(ValueError, match="provisioning records"):
        certification_policy.imported_keys(scope, [scope.key(certificate=True), scope.key()])


def _check_rule_scope(scope: CertificationScope, stage: Template) -> None:
    processing = policies(scope, None)["CertificationProcessing"]
    (grant,) = _grants(processing, "events:DescribeRule")
    names = {
        rule["Properties"]["Name"] for rule in stage.find_resources("AWS::Events::Rule").values()
    }
    assert len(names) == 3
    assert all(
        len(name) <= 64
        and any(
            fnmatchcase(scope.regional("events", f"rule/{name}"), pattern)
            for pattern in grant["Resource"]
        )
        for name in names
    )


def test_stage_tagging_requires_the_verified_collection_and_region(
    scope: CertificationScope,
) -> None:
    action = "apigateway:TagResource"
    assert not _grants(access(scope, None), action)
    (grant,) = _grants(access(scope, "abcdefghij"), action)
    assert grant["Resource"] == [f"arn:aws:apigateway:{scope.region}::/apis/abcdefghij/stages"]
    assert grant["Condition"] == {"StringEquals": {"aws:RequestedRegion": scope.region}}
    assert grant["Action"] == [action]
