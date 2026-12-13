from typing import cast

import pytest

from infra.account_kind import AccountKind
from infra.bootstrap_policy import execution_policy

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
                f"{ROLE_ARN_PREFIX}invoicing-replicate-certification",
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
