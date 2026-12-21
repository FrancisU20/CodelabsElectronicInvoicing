from collections.abc import Sequence
from json import dumps
from pathlib import Path

import pytest
from aws_cdk.assertions import Template

from infra import certification_policy
from infra.certification_grants import Grant
from infra.foundation_scope import FoundationScope
from infra.production_policy import policies
from infra.production_scope import ProductionScope
from infra.settings import Targets

pytestmark = pytest.mark.arch("§1.1 §1.2 §9")
DATA_ID = "00000000-0000-4000-8000-000000000001"
CERTIFICATE_ID = "00000000-0000-4000-8000-000000000002"
EXECUTOR = "role/InvoicingProductionFoundationExecution"
LIMIT = "InvoicingProductionReplication"
FORBIDDEN = {
    "iam:PutRolePermissionsBoundary",
    "iam:DeleteRolePermissionsBoundary",
    "iam:AttachRolePolicy",
    "kms:CreateKey",
    "kms:PutKeyPolicy",
    "kms:TagResource",
    "kms:Decrypt",
    "s3:GetObject",
    "dynamodb:GetItem",
    "dynamodb:PutItem",
    "dynamodb:Scan",
    "sts:AssumeRole",
    "ssm:GetParameter",
    "ssm:GetParameters",
}


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> ProductionScope:
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    return ProductionScope(Targets.from_environment(), DATA_ID, CERTIFICATE_ID)


def _inventory(scope: FoundationScope, command: Sequence[str]) -> str:
    if command[0] == "sts":
        if command[-1] == "Account":
            return scope.account
        return f"arn:aws:sts::{scope.account}:assumed-role/AWSReservedSSO_Test/session"
    if command[0] == "cloudformation":
        assert command[3] == "invoicing-production-foundation"
        if command[1] == "describe-stacks":
            return f"{scope.identity(EXECUTOR)} IMPORT_COMPLETE True"
        return f"CertificateKeyF39219A0 {CERTIFICATE_ID}\nDataKey17AFBB84 {DATA_ID}"
    assert command[0] == "kms"
    resource = command[3]
    purpose = "data" if resource.endswith(DATA_ID) else "certificates"
    return {
        "describe-key": (
            f"{resource} Enabled CUSTOMER ENCRYPT_DECRYPT SYMMETRIC_DEFAULT AWS_KMS False"
        ),
        "get-key-rotation-status": "True",
        "list-resource-tags": f"InvoicingPurpose\t{purpose}\nInvoicingScope\tinvoicing-production",
    }[command[1]]


def test_production_resources_require_separate_key_purposes_and_replica_limit(
    prod_foundation: Template, production: ProductionScope
) -> None:
    keys = prod_foundation.find_resources("AWS::KMS::Key")
    assert {
        logical: {tag["Key"]: tag["Value"] for tag in entry["Properties"]["Tags"]}
        for logical, entry in keys.items()
    } == {
        "DataKey17AFBB84": {"InvoicingScope": "invoicing-production", "InvoicingPurpose": "data"},
        "CertificateKeyF39219A0": {
            "InvoicingScope": "invoicing-production",
            "InvoicingPurpose": "certificates",
        },
    }
    prod_foundation.has_resource_properties(
        "AWS::IAM::Role",
        {
            "RoleName": "invoicing-replicate-production",
            "PermissionsBoundary": production.identity(f"policy/{LIMIT}"),
        },
    )


@pytest.mark.parametrize(
    ("mode", "fault"),
    [
        ("import", "account"),
        ("import", "session"),
        ("import", "swapped"),
        ("import", "wrong-region"),
        ("import", "scope"),
        ("import", "rotation"),
        ("installed", "swapped"),
        ("installed", "executor"),
        ("installed", "unstable"),
        ("installed", "inventory"),
    ],
)
def test_production_policy_rejects_unverified_ownership(
    production: ProductionScope, monkeypatch: pytest.MonkeyPatch, mode: str, fault: str
) -> None:
    def inventory(scope: FoundationScope, command: Sequence[str]) -> str:
        original = _inventory(scope, command)
        return {
            "account": {"Account": scope.targets.dev_account},
            "session": {"Arn": "unexpected"},
            "scope": {"list-resource-tags": original.replace("production", "certification")},
            "rotation": {"get-key-rotation-status": "False"},
            "executor": {"describe-stacks": original.replace(EXECUTOR, "role/other")},
            "unstable": {
                "describe-stacks": original.replace("IMPORT_COMPLETE", "UPDATE_IN_PROGRESS")
            },
            "inventory": {"list-stack-resources": original.replace(DATA_ID, CERTIFICATE_ID)},
        }.get(fault, {}).get(command[-1] if command[0] == "sts" else command[1], original)

    monkeypatch.setattr(certification_policy, "_read", inventory)
    records = [production.key(), production.key(certificate=True)]
    if fault == "swapped":
        records.reverse()
    if fault == "wrong-region":
        records[0] = records[0].replace("us-east-1", "us-west-1")
    with pytest.raises(ValueError):
        policies(production.targets, mode, records)


def test_import_can_only_read_and_tag_the_two_owned_keys(
    production: ProductionScope, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(certification_policy, "_read", _inventory)
    records = [production.key(), production.key(certificate=True)]
    bundle = policies(production.targets, "import", records)
    assert set(bundle) == {"ProductionKeyImport"}
    grants = bundle["ProductionKeyImport"]["Statement"]
    assert [grant["Resource"] for grant in grants] == [[record] for record in records]
    assert all(
        set(grant["Action"])
        == {
            "kms:DescribeKey",
            "kms:GetKeyPolicy",
            "kms:GetKeyRotationStatus",
            "kms:ListResourceTags",
            "kms:TagResource",
        }
        and grant["Condition"]["StringEquals"]["aws:ResourceTag/InvoicingScope"]
        == "invoicing-production"
        for grant in grants
    )


def test_installed_executor_cannot_reach_certification_data_or_change_the_boundary(
    production: ProductionScope, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(certification_policy, "_read", _inventory)
    records = [production.key(), production.key(certificate=True)]
    bundle = policies(production.targets, "installed", records)
    boundary = bundle.pop(LIMIT)
    assert "certification" not in dumps(bundle)
    _assert_replica_keys(boundary, production)
    _assert_lifecycle_scope(bundle["ProductionFoundation"])
    grants = [grant for policy in bundle.values() for grant in policy["Statement"]]
    assert not any("*" in grant["Resource"] for grant in grants)
    assert {action for grant in grants for action in grant["Action"]}.isdisjoint(FORBIDDEN)
    (created,) = [grant for grant in grants if "iam:CreateRole" in grant["Action"]]
    assert created["Condition"]["ArnEquals"]["iam:PermissionsBoundary"] == production.identity(
        f"policy/{LIMIT}"
    )
    (delegated,) = [grant for grant in grants if "iam:PassRole" in grant["Action"]]
    assert delegated["Resource"] == [production.identity("role/invoicing-replicate-production")]
    assert delegated["Condition"] == {"StringEquals": {"iam:PassedToService": "s3.amazonaws.com"}}


def _assert_lifecycle_scope(policy: Grant) -> None:
    assert {
        path
        for grant in policy["Statement"]
        if "s3:PutLifecycleConfiguration" in grant["Action"]
        for path in grant["Resource"]
    } == {
        f"arn:aws:s3:::invoicing-production-{purpose}-222222222222-us-east-1"
        for purpose in ("journal", "fiscal", "staging")
    }


def _assert_replica_keys(boundary: Grant, production: ProductionScope) -> None:
    assert production.targets.certification_key_arn not in dumps(boundary)
    assert production.key(certificate=True) not in dumps(boundary)
    assert {
        (
            tuple(grant["Resource"]),
            tuple(grant["Action"]),
            grant["Condition"]["StringEquals"]["kms:ViaService"],
            grant["Condition"]["StringEquals"]["kms:EncryptionContext:aws:s3:arn"],
        )
        for grant in boundary["Statement"]
        if "kms:Decrypt" in grant["Action"]
    } == {
        (
            (key_arn,),
            actions,
            "s3.us-east-1.amazonaws.com",
            f"arn:aws:s3:::invoicing-production-{purpose}-{owner}-us-east-1",
        )
        for purpose in ("journal", "fiscal")
        for owner, key_arn, actions in (
            (production.account, production.key(), ("kms:Decrypt",)),
            (
                production.targets.evidence_account,
                production.targets.production_key_arn,
                ("kms:Encrypt", "kms:Decrypt"),
            ),
        )
    }


def test_version_acl_read_matches_only_production_replication_sources(
    production: ProductionScope,
    prod_foundation: Template,
    certification_foundation: Template,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(certification_policy, "_read", _inventory)
    records = [production.key(), production.key(certificate=True)]
    boundary = policies(production.targets, "installed", records)[LIMIT]
    (role,) = prod_foundation.find_resources("AWS::IAM::Role").values()
    (policy,) = role["Properties"]["Policies"]
    expected = {
        f"arn:aws:s3:::invoicing-production-{purpose}-222222222222-us-east-1/*"
        for purpose in ("journal", "fiscal")
    }
    action = "s3:GetObjectVersionAcl"
    assert action not in dumps(certification_foundation.to_json())
    assert all(
        {path for grant in statements if action in grant["Action"] for path in grant["Resource"]}
        == expected
        for statements in (boundary["Statement"], policy["PolicyDocument"]["Statement"])
    )
