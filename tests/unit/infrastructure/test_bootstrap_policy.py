from fnmatch import fnmatchcase
from typing import cast

import pytest
from aws_cdk.assertions import Template

from infra.account_kind import AccountKind
from infra.bootstrap_policy import execution_policy
from infra.deployment_names import DEV_CELCER_FOUNDATION, PRODUCTION_FOUNDATION

pytestmark = pytest.mark.arch("§1.2")

ACCOUNT = "111111111111"
REGION = "us-east-1"
PROVIDER = f"arn:aws:iam::{ACCOUNT}:oidc-provider/token.actions.githubusercontent.com"
ROLE_ARN_PREFIX = f"arn:aws:iam::{ACCOUNT}:role/"
KMS_KEY_HANDLER_ACTIONS = {
    "kms:CreateKey",
    "kms:PutKeyPolicy",
    "kms:EnableKeyRotation",
    "kms:TagResource",
    "kms:DescribeKey",
    "kms:GetKeyPolicy",
    "kms:GetKeyRotationStatus",
    "kms:ListResourceTags",
}


@pytest.mark.parametrize(
    ("kind", "expected_identities"),
    [
        (AccountKind.DEV, {PROVIDER, f"{ROLE_ARN_PREFIX}GithubDeployDev"}),
        (
            AccountKind.PROD,
            {
                PROVIDER,
                f"{ROLE_ARN_PREFIX}GithubDeployProd",
                f"{ROLE_ARN_PREFIX}invoicing-replicate-production",
            },
        ),
        (AccountKind.EVIDENCE, set()),
    ],
)
def test_execution_policy_has_no_wildcard_action_and_scopes_iam(
    kind: AccountKind, expected_identities: set[str]
) -> None:
    policy = execution_policy(ACCOUNT, REGION, kind)
    statements = cast(list[dict[str, list[str]]], policy["Statement"])
    actions = {action for statement in statements for action in statement["Action"]}
    iam_resources = {
        resource
        for statement in statements
        if "iam:*" in statement["Action"]
        for resource in statement["Resource"]
    }

    assert actions.isdisjoint({"*", "kms:DisableKey", "kms:ScheduleKeyDeletion"})
    assert actions >= KMS_KEY_HANDLER_ACTIONS
    assert [
        statement["Action"]
        for statement in statements
        for resource in statement["Resource"]
        if resource == "*" or resource.endswith((":::*", "table/*"))
    ] == [["kms:CreateKey"]]
    assert iam_resources == expected_identities
    ssm_permissions = [
        (action, resource)
        for statement in statements
        for action in statement["Action"]
        if action.startswith("ssm:")
        for resource in statement["Resource"]
    ]
    assert ssm_permissions == [
        (action, f"arn:aws:ssm:{REGION}:{ACCOUNT}:parameter/cdk-bootstrap/hnb659fds/version")
        for action in ("ssm:GetParameter", "ssm:GetParameters")
    ]
    assert all(
        account not in resource
        for account in ("222222222222", "333333333333")
        for statement in statements
        for resource in statement["Resource"]
    )


FORBIDDEN_DEV_STORAGE_ACTIONS = {
    "s3:*",
    "s3:PutReplicationConfiguration",
    "s3:ListBucket",
    "dynamodb:*",
    "dynamodb:GetItem",
    "dynamodb:Scan",
    "dynamodb:PutItem",
    "dynamodb:DeleteItem",
    "dynamodb:Query",
}


def test_dev_policy_limits_storage_to_celcer_foundation(celcer_foundation: Template) -> None:
    statements = cast(
        list[dict[str, list[str]]], execution_policy(ACCOUNT, REGION, AccountKind.DEV)["Statement"]
    )
    assert statements == execution_policy(ACCOUNT, REGION, cast(AccountKind, "dev"))["Statement"]
    tables = celcer_foundation.find_resources("AWS::DynamoDB::Table")
    buckets = celcer_foundation.find_resources("AWS::S3::Bucket")
    assets = f"arn:aws:s3:::cdk-hnb659fds-assets-{ACCOUNT}-{REGION}/*"
    expected = {
        f"arn:aws:s3:::{bucket['Properties']['BucketName']}" for bucket in buckets.values()
    } | {
        f"arn:aws:dynamodb:{REGION}:{ACCOUNT}:table/{table['Properties']['TableName']}"
        for table in tables.values()
    }
    storage = [
        statement
        for statement in statements
        if any(action.startswith(("s3:", "dynamodb:")) for action in statement["Action"])
    ]
    expected.add(assets)

    assert len(tables) == 1 and len(buckets) == 4
    assert {resource for statement in storage for resource in statement["Resource"]} == expected
    actions = {action for statement in storage for action in statement["Action"]}
    assert {"s3:CreateBucket", "dynamodb:CreateTable"} <= actions
    assert actions.isdisjoint(FORBIDDEN_DEV_STORAGE_ACTIONS)
    assert all(
        statement["Resource"] == [assets]
        for statement in storage
        if {"s3:GetObject", "s3:GetObjectVersion"}.intersection(statement["Action"])
    )


POLICY_LIFECYCLE = {
    "iam:CreatePolicy",
    "iam:DeletePolicy",
    "iam:GetPolicy",
    "iam:GetPolicyVersion",
    "iam:ListPolicyVersions",
    "iam:CreatePolicyVersion",
    "iam:DeletePolicyVersion",
    "iam:TagPolicy",
    "iam:UntagPolicy",
    "iam:ListPolicyTags",
}


@pytest.mark.parametrize("kind", tuple(AccountKind))
def test_execution_policy_covers_foundation_managed_policies(
    kind: AccountKind,
    celcer_foundation: Template,
    prod_foundation: Template,
) -> None:
    foundations = {
        AccountKind.DEV: {DEV_CELCER_FOUNDATION: celcer_foundation},
        AccountKind.PROD: {
            PRODUCTION_FOUNDATION: prod_foundation,
        },
        AccountKind.EVIDENCE: {},
    }[kind]
    statements = cast(
        list[dict[str, list[str]]], execution_policy(ACCOUNT, REGION, kind)["Statement"]
    )
    lifecycle = [entry for entry in statements if "iam:CreatePolicy" in entry["Action"]]
    assert len(lifecycle) == int(bool(foundations))
    if not foundations:
        return
    assert set(lifecycle[0]["Action"]) == POLICY_LIFECYCLE
    _assert_policy_resources(foundations, lifecycle[0]["Resource"])


def _assert_policy_resources(foundations: dict[str, Template], patterns: list[str]) -> None:
    prefix = ROLE_ARN_PREFIX.removesuffix("role/") + "policy/"
    assert set(patterns) == {f"{prefix}{stack}-RestoreInventoryAccess*" for stack in foundations}
    resources = [
        f"{prefix}{stack}-{logical_id}-XXXXXXXXXXXX"
        for stack, template in foundations.items()
        for logical_id, policy in template.find_resources("AWS::IAM::ManagedPolicy").items()
        if "ManagedPolicyName" not in policy["Properties"]
    ]
    assert len(resources) >= len(foundations)
    assert all(
        any(fnmatchcase(resource, pattern) for pattern in patterns) for resource in resources
    )
    assert not any(
        fnmatchcase(f"{prefix}{stack}-Other-XXXXXXXXXXXX", pattern)
        for stack in foundations
        for pattern in patterns
    )
