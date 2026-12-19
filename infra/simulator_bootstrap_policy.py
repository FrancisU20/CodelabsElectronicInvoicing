from json import dumps
from re import fullmatch
from sys import argv

from infra.deployment_names import (
    DEV_SIMULATOR_FUNCTIONS,
    DEV_SIMULATORS,
    bootstrap_bucket_name,
    bootstrap_version_arn,
    storage_name,
)
from infra.settings import ACCOUNT_ID, AWS_REGION


def simulator_execution_policy(
    account: str, region: str, *, rehearsal_asset: str | None = None
) -> dict[str, object]:
    if not ACCOUNT_ID.fullmatch(account) or not AWS_REGION.fullmatch(region):
        raise ValueError("Expected a valid dev account and region")
    if rehearsal_asset is not None and not fullmatch(r"[a-f0-9]{64}\.zip", rehearsal_asset):
        raise ValueError("Invalid rehearsal package")
    rehearsal = rehearsal_asset is not None
    asset_bucket = f"arn:aws:s3:::{bootstrap_bucket_name(account, region)}"
    statements = [
        *_simulator_statements(account, region, rehearsal),
        _receipt_bucket_policy(account, region, rehearsal),
        {
            "Effect": "Allow",
            "Action": ["s3:GetObject", "s3:GetObjectVersion"],
            "Resource": [f"{asset_bucket}/{rehearsal_asset or '*'}"],
        },
    ]
    if not rehearsal:
        statements.append(
            {
                "Effect": "Allow",
                "Action": ["ssm:GetParameter", "ssm:GetParameters"],
                "Resource": [bootstrap_version_arn(account, region)],
            }
        )
    return {"Version": "2012-10-17", "Statement": statements}


def _simulator_statements(account: str, region: str, rehearsal: bool) -> list[dict[str, object]]:
    names = (
        ("invoicing-rehearsal-sri-simulator", "invoicing-rehearsal-email-simulator")
        if rehearsal
        else DEV_SIMULATOR_FUNCTIONS
    )
    table = "invoicing-rehearsal-simulators" if rehearsal else DEV_SIMULATORS
    functions = [f"arn:aws:lambda:{region}:{account}:function:{name}" for name in names]
    groups = [f"arn:aws:logs:{region}:{account}:log-group:/aws/lambda/{name}" for name in names]
    roles = [f"arn:aws:iam::{account}:role/{name}" for name in names]
    return [
        *_functions(functions, rehearsal),
        *_logs(groups, region, rehearsal),
        *_roles(roles, rehearsal),
        {
            "Effect": "Allow",
            "Resource": [f"arn:aws:dynamodb:{region}:{account}:table/{table}"],
            "Action": [
                "dynamodb:CreateTable",
                "dynamodb:DescribeTable",
                "dynamodb:DescribeContinuousBackups",
                "dynamodb:DescribeTimeToLive",
                "dynamodb:UpdateTimeToLive",
                "dynamodb:ListTagsOfResource",
                "dynamodb:TagResource",
                "dynamodb:DescribeContributorInsights",
                "dynamodb:DescribeKinesisStreamingDestination",
                "dynamodb:DescribeTableReplicaAutoScaling",
                "dynamodb:GetResourcePolicy",
            ]
            if rehearsal
            else ["dynamodb:*"],
        },
    ]


def _functions(functions: list[str], rehearsal: bool) -> list[dict[str, object]]:
    if rehearsal:
        return [
            {
                "Effect": "Allow",
                "Resource": functions,
                "Action": [
                    "lambda:CreateFunction",
                    "lambda:GetFunction",
                    "lambda:GetFunctionConfiguration",
                    "lambda:GetFunctionCodeSigningConfig",
                    "lambda:GetFunctionRecursionConfig",
                    "lambda:GetFunctionScalingConfig",
                    "lambda:GetRuntimeManagementConfig",
                    "lambda:TagResource",
                    "lambda:ListTags",
                    "lambda:PutFunctionConcurrency",
                    "lambda:GetFunctionConcurrency",
                ],
            },
            {
                "Effect": "Allow",
                "Resource": [functions[0]],
                "Action": ["lambda:CreateFunctionUrlConfig"],
                "Condition": {"StringEquals": {"lambda:FunctionUrlAuthType": "AWS_IAM"}},
            },
            {
                "Effect": "Allow",
                "Resource": [functions[0]],
                "Action": ["lambda:GetFunctionUrlConfig"],
            },
        ]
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
    ]


def _logs(groups: list[str], region: str, rehearsal: bool) -> list[dict[str, object]]:
    return [
        {
            "Effect": "Allow",
            "Resource": groups + [f"{group}:*" for group in groups],
            "Action": [
                "logs:CreateLogGroup",
                "logs:PutRetentionPolicy",
                "logs:TagResource",
                "logs:ListTagsForResource",
                "logs:TagLogGroup",
                "logs:ListTagsLogGroup",
                "logs:GetDataProtectionPolicy",
            ]
            if rehearsal
            else [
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
    ]


def _roles(roles: list[str], rehearsal: bool) -> list[dict[str, object]]:
    return [
        {
            "Effect": "Allow",
            "Resource": roles,
            "Action": [
                "iam:CreateRole",
                "iam:GetRole",
                "iam:TagRole",
                "iam:PutRolePolicy",
                "iam:GetRolePolicy",
                "iam:ListRolePolicies",
                "iam:ListAttachedRolePolicies",
            ]
            if rehearsal
            else [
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
    ]


def _receipt_bucket_policy(account: str, region: str, rehearsal: bool) -> dict[str, object]:
    name = storage_name("rehearsal" if rehearsal else "dev", "sri-receipts", account, region)
    return {
        "Effect": "Allow",
        "Action": [
            "s3:CreateBucket",
            "s3:GetBucket*",
            "s3:GetEncryptionConfiguration",
            "s3:PutEncryptionConfiguration",
            "s3:PutBucketPolicy",
            "s3:PutBucketVersioning",
            "s3:PutBucketPublicAccessBlock",
            "s3:PutBucketTagging",
            "s3:GetLifecycleConfiguration",
            "s3:PutLifecycleConfiguration",
        ]
        if rehearsal
        else [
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
