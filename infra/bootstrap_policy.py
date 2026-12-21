import json
from collections.abc import Sequence
from itertools import product
from sys import argv

from infra.account_kind import AccountKind
from infra.certification_statement import CertificationStatement
from infra.deployment_names import (
    DEV_CELCER_FOUNDATION,
    PROD_FOUNDATIONS,
    bootstrap_bucket_name,
    bootstrap_version_arn,
    replication_role_name,
    storage_name,
)
from infra.foundation_actions import TABLE_ACTIONS, bucket_grants
from infra.github_deployment import DEV_ROLE_NAME, GITHUB_OIDC_HOST, PROD_ROLE_NAME
from infra.settings import ACCOUNT_ID, AWS_REGION
from infra.storage_kind import StorageKind
from invoicing.ports.services.certificate_scope import DEV_CELCER

STORAGE_ENVIRONMENTS = {
    AccountKind.DEV: (DEV_CELCER,),
    AccountKind.PROD: ("production",),
    AccountKind.EVIDENCE: ("certification", "production"),
}
RESTORE_POLICY_ACTIONS = [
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
]
KEY_MANAGEMENT_ACTIONS = [
    "kms:DescribeKey",
    "kms:PutKeyPolicy",
    "kms:EnableKeyRotation",
    "kms:GetKeyPolicy",
    "kms:GetKeyRotationStatus",
    "kms:ListResourceTags",
    "kms:TagResource",
    "kms:UntagResource",
    "kms:UpdateKeyDescription",
]


def execution_policy(account: str, region: str, kind: AccountKind) -> dict[str, object]:
    if not ACCOUNT_ID.fullmatch(account) or not AWS_REGION.fullmatch(region):
        raise ValueError("Bootstrap policy requires a valid AWS account and region")
    kind = AccountKind(kind)
    environments = STORAGE_ENVIRONMENTS[kind]
    statements = [
        *_storage_statements(account, region, kind),
        _statement(
            ["s3:GetObject", "s3:GetObjectVersion"],
            [
                f"arn:aws:s3:::{bootstrap_bucket_name(account, region)}/*",
            ],
        ),
        _statement(
            ["ssm:GetParameter", "ssm:GetParameters"], [bootstrap_version_arn(account, region)]
        ),
        _statement(["kms:CreateKey"], ["*"]),
        _statement(KEY_MANAGEMENT_ACTIONS, [f"arn:aws:kms:{region}:{account}:key/*"]),
    ]
    if kind is not AccountKind.EVIDENCE:
        statements.extend(
            [
                _statement(
                    TABLE_ACTIONS.split() if kind is AccountKind.DEV else ["dynamodb:*"],
                    [
                        f"arn:aws:dynamodb:{region}:{account}:table/invoicing-{environment}"
                        for environment in environments
                    ],
                ),
                _statement(["iam:*"], _identity_resources(account, kind)),
                _restore_inventory_policy(account, kind),
            ]
        )
    return {"Version": "2012-10-17", "Statement": statements}


def _restore_inventory_policy(account: str, kind: AccountKind) -> CertificationStatement:
    stacks = (DEV_CELCER_FOUNDATION,) if kind is AccountKind.DEV else PROD_FOUNDATIONS
    return _statement(
        RESTORE_POLICY_ACTIONS,
        [f"arn:aws:iam::{account}:policy/{stack}-RestoreInventoryAccess*" for stack in stacks],
    )


def _storage_statements(
    account: str, region: str, kind: AccountKind
) -> Sequence[CertificationStatement]:
    if kind is AccountKind.DEV:
        return bucket_grants(
            lambda purpose: f"arn:aws:s3:::{storage_name(DEV_CELCER, purpose, account, region)}",
            replicated=False,
        )
    environments = STORAGE_ENVIRONMENTS[kind]
    purposes = (
        (StorageKind.JOURNAL, StorageKind.FISCAL)
        if kind is AccountKind.EVIDENCE
        else tuple(StorageKind)
    )
    buckets = [
        f"arn:aws:s3:::{storage_name(environment, purpose, account, region)}"
        for environment, purpose in product(environments, purposes)
    ]
    return [_statement(["s3:*"], buckets + [f"{bucket}/*" for bucket in buckets])]


def _identity_resources(account: str, kind: AccountKind) -> list[str]:
    role_names = (
        [DEV_ROLE_NAME]
        if kind is AccountKind.DEV
        else [
            PROD_ROLE_NAME,
            *map(replication_role_name, STORAGE_ENVIRONMENTS[kind]),
        ]
    )
    return [
        f"arn:aws:iam::{account}:oidc-provider/{GITHUB_OIDC_HOST}",
        *(f"arn:aws:iam::{account}:role/{name}" for name in role_names),
    ]


def _statement(actions: list[str], resources: list[str]) -> CertificationStatement:
    return {"Effect": "Allow", "Action": actions, "Resource": resources}


def main(arguments: Sequence[str]) -> None:
    if len(arguments) != 3:
        raise SystemExit(
            "Usage: python -m infra.bootstrap_policy <account> <region> <dev|prod|evidence>"
        )
    account, region, kind = arguments
    try:
        policy = execution_policy(account, region, AccountKind(kind))
    except ValueError as error:
        raise SystemExit(str(error)) from error
    print(json.dumps(policy, indent=2))


if __name__ == "__main__":
    main(argv[1:])
