from json import dumps
from sys import argv

from infra.deployment_names import (
    DEV_SIMULATOR_FUNCTIONS,
    DEV_SIMULATORS,
    bootstrap_bucket_name,
    bootstrap_version_arn,
    storage_name,
)
from infra.settings import ACCOUNT_ID, AWS_REGION


def simulator_execution_policy(account: str, region: str) -> dict[str, object]:
    if not ACCOUNT_ID.fullmatch(account) or not AWS_REGION.fullmatch(region):
        raise ValueError("Expected a valid dev account and region")
    asset_bucket = f"arn:aws:s3:::{bootstrap_bucket_name(account, region)}"
    return {
        "Version": "2012-10-17",
        "Statement": [
            *_simulator_statements(account, region),
            _receipt_bucket_policy(account, region),
            {
                "Effect": "Allow",
                "Action": ["s3:GetObject", "s3:GetObjectVersion"],
                "Resource": [f"{asset_bucket}/*"],
            },
            {
                "Effect": "Allow",
                "Action": ["ssm:GetParameter", "ssm:GetParameters"],
                "Resource": [bootstrap_version_arn(account, region)],
            },
        ],
    }


def _simulator_statements(account: str, region: str) -> list[dict[str, object]]:
    functions = [
        f"arn:aws:lambda:{region}:{account}:function:{name}" for name in DEV_SIMULATOR_FUNCTIONS
    ]
    groups = [
        f"arn:aws:logs:{region}:{account}:log-group:/aws/lambda/{name}"
        for name in DEV_SIMULATOR_FUNCTIONS
    ]
    roles = [f"arn:aws:iam::{account}:role/{name}" for name in DEV_SIMULATOR_FUNCTIONS]
    return [
        {
            "Effect": "Allow",
            "Resource": functions,
            "Action": [
                "lambda:CreateFunction",
                "lambda:DeleteFunction",
                "lambda:GetFunction",
                "lambda:GetFunctionConfiguration",
                "lambda:GetFunctionCodeSigningConfig",
                "lambda:GetFunctionRecursionConfig",
                "lambda:GetFunctionScalingConfig",
                "lambda:GetRuntimeManagementConfig",
                "lambda:UpdateFunctionCode",
                "lambda:UpdateFunctionConfiguration",
                "lambda:TagResource",
                "lambda:UntagResource",
                "lambda:ListTags",
                "lambda:CreateFunctionUrlConfig",
                "lambda:GetFunctionUrlConfig",
                "lambda:UpdateFunctionUrlConfig",
                "lambda:DeleteFunctionUrlConfig",
            ],
        },
        {
            "Effect": "Allow",
            "Resource": groups + [f"{group}:*" for group in groups],
            "Action": [
                "logs:CreateLogGroup",
                "logs:DeleteLogGroup",
                "logs:PutRetentionPolicy",
                "logs:DeleteRetentionPolicy",
                "logs:TagResource",
                "logs:UntagResource",
                "logs:ListTagsForResource",
                "logs:TagLogGroup",
                "logs:UntagLogGroup",
                "logs:ListTagsLogGroup",
                "logs:GetDataProtectionPolicy",
                "logs:DeleteDataProtectionPolicy",
            ],
        },
        {
            "Effect": "Allow",
            "Resource": ["*"],
            "Action": [
                "logs:DescribeLogGroups",
                "logs:DescribeIndexPolicies",
                "logs:DescribeResourcePolicies",
            ],
            "Condition": {"StringEquals": {"aws:RequestedRegion": region}},
        },
        {
            "Effect": "Allow",
            "Resource": roles,
            "Action": [
                "iam:CreateRole",
                "iam:DeleteRole",
                "iam:GetRole",
                "iam:TagRole",
                "iam:UntagRole",
                "iam:UpdateAssumeRolePolicy",
                "iam:PutRolePolicy",
                "iam:GetRolePolicy",
                "iam:DeleteRolePolicy",
                "iam:ListRolePolicies",
                "iam:ListAttachedRolePolicies",
            ],
        },
        {
            "Effect": "Allow",
            "Resource": roles,
            "Action": ["iam:PassRole"],
            "Condition": {"StringEquals": {"iam:PassedToService": "lambda.amazonaws.com"}},
        },
        {
            "Effect": "Allow",
            "Resource": [f"arn:aws:dynamodb:{region}:{account}:table/{DEV_SIMULATORS}"],
            "Action": ["dynamodb:*"],
        },
    ]


def _receipt_bucket_policy(account: str, region: str) -> dict[str, object]:
    name = storage_name("dev", "sri-receipts", account, region)
    return {
        "Effect": "Allow",
        "Action": [
            "s3:CreateBucket",
            "s3:DeleteBucket",
            "s3:GetBucket*",
            "s3:PutBucket*",
            "s3:GetLifecycleConfiguration",
            "s3:PutLifecycleConfiguration",
            "s3:GetEncryptionConfiguration",
            "s3:PutEncryptionConfiguration",
        ],
        "Resource": [f"arn:aws:s3:::{name}"],
    }


def main(arguments: list[str]) -> None:
    if len(arguments) != 2:
        raise SystemExit("Usage: python -m infra.simulator_bootstrap_policy <dev-account> <region>")
    try:
        policy = simulator_execution_policy(*arguments)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    print(dumps(policy, indent=2))


if __name__ == "__main__":
    main(argv[1:])
